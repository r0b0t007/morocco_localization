"""The "Facture Maroc" print format (CHW-104).

Fictional data only: the isolated company, customer and service item of the invoice numbering
tests, with made-up identifiers, TVA rates through item tax templates (20, 10, exempt). Everything is rolled
back after each test.

The golden files (tests/golden/) hold the rendered HTML of an invoice and a credit note, with the
dates, number format, address and bank pinned so that they do not depend on the site. After a
deliberate change of the layout, regenerate them with ML_UPDATE_GOLDEN=1 and review the diff.
"""

import os
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import getdate

from morocco_localization import invoice_numbering, invoice_print, legal_identifiers
from morocco_localization.amount_in_words import FrenchAmountInWords
from morocco_localization.invoice_print import Numbers, ml_facture
from morocco_localization.tests.test_invoice_numbering import (
	COMPANY,
	CUSTOMER,
	ITEM,
	_ensure_records,
	invoice,
)

SAVEPOINT = "test_invoice_print"
TEMPLATE = ("morocco_localization", "print_format", "facture_maroc", "facture_maroc.html")
GOLDEN = os.path.join(os.path.dirname(__file__), "golden")
SELLER = {
	"ice": "000000000000001",
	"identifiant_fiscal": "00000001",
	"registre_commerce": "00001 Exemple",
	"taxe_professionnelle": "00000002",
	"cnss": "0000003",
	"forme_juridique": "SARL",
	"capital_social": 100000,
}
CUSTOMER_ICE = "000000000000002"


def _tax_account() -> str:
	"""A TVA account of the test company; created when the site's chart has none (a CI site set up
	for another country)."""
	name = frappe.db.get_value(
		"Account", {"company": COMPANY, "account_type": "Tax", "is_group": 0}, "name", order_by="lft"
	)
	if name:
		return name
	parent = frappe.db.get_value(
		"Account", {"company": COMPANY, "root_type": "Liability", "is_group": 1}, "name", order_by="lft desc"
	)
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": "_Test ML TVA facturée",
				"company": COMPANY,
				"parent_account": parent,
				"account_type": "Tax",
				"root_type": "Liability",
			}
		)
		.insert(ignore_permissions=True)
		.name
	)


def _ensure_tax_templates() -> dict[int, str]:
	templates = {}
	for rate in (20, 10, 0):
		title = f"_Test ML TVA {rate}"
		name = frappe.db.get_value("Item Tax Template", {"title": title, "company": COMPANY}, "name")
		if not name:
			name = (
				frappe.get_doc(
					{
						"doctype": "Item Tax Template",
						"title": title,
						"company": COMPANY,
						"taxes": [{"tax_type": _tax_account(), "tax_rate": rate}],
					}
				)
				.insert(ignore_permissions=True)
				.name
			)
		templates[rate] = name
	return templates


def _other_account() -> str:
	"""An account for a charge that is not TVA (a stamp duty)."""
	return frappe.db.get_value(
		"Account",
		{
			"company": COMPANY,
			"is_group": 0,
			"root_type": "Expense",
			"account_type": ("in", ["", None, "Chargeable"]),
		},
		"name",
		order_by="lft",
	)


def render(doc) -> str:
	path = frappe.get_app_path("morocco_localization", *TEMPLATE)
	return frappe.render_template(frappe.read_file(path), {"doc": doc})


def apps(with_brand: bool):
	"""The site's apps, with or without the brand app."""
	installed = [app for app in frappe.get_installed_apps() if app != invoice_print.BRAND_APP]
	return patch.object(
		invoice_print.frappe,
		"get_installed_apps",
		return_value=[*installed, invoice_print.BRAND_APP] if with_brand else installed,
	)


def normalise(html: str) -> str:
	return "\n".join(line.strip() for line in html.splitlines() if line.strip()) + "\n"


class TestInvoicePrint(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_ensure_records()
		cls.templates = _ensure_tax_templates()

	def setUp(self):
		super().setUp()
		frappe.db.savepoint(SAVEPOINT)
		frappe.db.set_value("Company", COMPANY, {**SELLER, "company_logo": None})
		frappe.db.set_value("Customer", CUSTOMER, "ice", CUSTOMER_ICE)
		frappe.clear_document_cache("Company", COMPANY)
		# The test lines repeat the one test item; a fresh site refuses that by default.
		frappe.db.set_single_value("Selling Settings", "allow_multiple_items", 1)
		for patcher in (
			patch.object(Numbers, "number_format", staticmethod(lambda currency: "#,###.##")),
			patch.object(invoice_numbering, "is_enabled", return_value=False),
			patch.object(invoice_print, "mentions", return_value=""),
			patch.object(invoice_print, "default_payment_mode", return_value=""),
		):
			patcher.start()
			self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.clear_document_cache("Company", COMPANY)
		super().tearDown()

	# Builders

	def items(self):
		return [
			{
				"item_code": ITEM,
				"item_name": "Moule à manqué 24 cm",
				"qty": 3,
				"price_list_rate": 125,
				"discount_percentage": 20,
				"rate": 100,
				"item_tax_template": self.templates[20],
			},
			{
				"item_code": ITEM,
				"item_name": "Farine T55, sac de 25 kg",
				"qty": 2,
				"rate": 250.5,
				"item_tax_template": self.templates[10],
			},
		]

	def line(self, rate, qty=1, **fields):
		return {"item_code": ITEM, "item_name": "Article exemple", "qty": qty, "rate": rate, **fields}

	def tva(self, rate=20, **fields):
		return {
			"charge_type": "On Net Total",
			"account_head": _tax_account(),
			"description": "TVA",
			"rate": rate,
			**fields,
		}

	def draft(self, items=None, taxes=None, **fields):
		"""A saved draft: ERPNext stores its item-wise tax details."""
		return invoice(
			items=items or self.items(),
			taxes=taxes or [self.tva()],
			disable_rounded_total=0,
			po_no="CMD-0042",
			**fields,
		)

	def issued(self, doc, name="FA-2021-00001"):
		"""The draft as an issued invoice, in memory only."""
		doc.name = name
		doc.docstatus = 1
		return doc

	def unsaved(self, items, taxes=None, name="FA-2021-00002", **fields):
		"""An issued invoice in memory, calculated but never validated."""
		doc = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"name": name,
				"company": COMPANY,
				"customer": CUSTOMER,
				"customer_name": CUSTOMER,
				"currency": frappe.get_cached_value("Company", COMPANY, "default_currency"),
				"conversion_rate": 1,
				"posting_date": "2021-03-20",
				"ice_client": CUSTOMER_ICE,
				"items": [{"uom": "Unité", **row} for row in items],
				"taxes": taxes or [self.tva()],
				"docstatus": 1,
				**fields,
			}
		)
		doc.calculate_taxes_and_totals()
		return doc

	def credit_note(self, original):
		return self.unsaved(
			[self.line(100, qty=-1, item_name="Moule à manqué 24 cm")],
			name="AV-2021-00001",
			is_return=1,
			return_against=original.name,
		)

	def totals(self, f):
		return [(row.label, row.value) for row in f.totals]

	def summary(self, f):
		return [(row.rate, row.base, row.amount) for row in f.tva]

	# Content

	def test_invoice_content(self):
		doc = self.draft()
		self.assertEqual(doc.ice_client, CUSTOMER_ICE)
		self.assertEqual(doc.in_words, "neuf cent onze dirhams")
		f = ml_facture(self.issued(doc))

		self.assertEqual((f.title.heading, f.title.number, f.title.note), ("Facture", "FA-2021-00001", ""))
		self.assertEqual(self.summary(f), [("20 %", "300.00", "60.00"), ("10 %", "501.00", "50.10")])
		self.assertEqual(
			self.totals(f),
			[
				("Total HT", "801.00"),
				("Total TVA", "110.10"),
				("Total TTC", "911.10"),
				("Arrondi", "- 0.10"),
				("Net à payer", "911.00"),
			],
		)
		self.assertEqual([row.label for row in f.totals if row.strong], ["Net à payer"])
		# The rounded amount to pay is not the total TTC: no "TTC" after it.
		self.assertEqual(f.words, "neuf cent onze dirhams")
		self.assertTrue(f.lines.show_discount and f.lines.show_tva)
		first, second = f.lines.rows
		self.assertEqual(
			(first.qty, first.price, first.discount, first.amount, first.tva),
			("3", "125.00", "20 %", "300.00", "20 %"),
		)
		# No discount on this line: its own rate, whatever the price list says.
		self.assertEqual(
			(second.qty, second.price, second.discount, second.amount, second.tva),
			("2", "250.50", "", "501.00", "10 %"),
		)
		self.assertEqual([label for label, _value in f.seller.ids], ["RC", "IF", "TP", "ICE", "CNSS"])
		self.assertEqual(f.seller.capital, "100,000.00 " + doc.currency)
		self.assertIn(("ICE", CUSTOMER_ICE), f.client.ids)
		self.assertIn(("Votre commande", "CMD-0042"), f.references)

	def test_tva_without_item_tax_template(self):
		"""The rate of the tax row itself: ERPNext saves no taxable amount per line."""
		doc = self.draft(items=[self.line(100, qty=3), self.line(250.5, qty=2)])
		f = ml_facture(self.issued(doc))
		self.assertEqual(self.summary(f), [("20 %", "801.00", "160.20")])
		self.assertFalse(f.lines.show_tva)
		self.assertEqual(
			self.totals(f)[:3], [("Total HT", "801.00"), ("Total TVA", "160.20"), ("Total TTC", "961.20")]
		)

	def test_exempt_lines(self):
		doc = self.draft(
			items=[
				self.line(1000, item_tax_template=self.templates[20]),
				self.line(500, item_tax_template=self.templates[0]),
			]
		)
		f = ml_facture(self.issued(doc))
		self.assertEqual(self.summary(f), [("20 %", "1,000.00", "200.00"), ("Exonéré", "500.00", "")])
		self.assertEqual([row.tva for row in f.lines.rows], ["20 %", "Exonéré"])
		self.assertEqual(
			self.totals(f), [("Total HT", "1,500.00"), ("Total TVA", "200.00"), ("Total TTC", "1,700.00")]
		)
		self.assertEqual(f.words, "mille sept cents dirhams TTC")

	def test_prices_including_tva(self):
		doc = self.draft(items=[self.line(120)], taxes=[self.tva(included_in_print_rate=1)])
		f = ml_facture(self.issued(doc))
		row = f.lines.rows[0]
		self.assertEqual((row.price, row.amount), ("100.00", "100.00"))
		self.assertEqual(
			self.totals(f), [("Total HT", "100.00"), ("Total TVA", "20.00"), ("Total TTC", "120.00")]
		)
		self.assertEqual(self.summary(f), [("20 %", "100.00", "20.00")])

	def test_discount_on_grand_total(self):
		"""ERPNext takes it off the lines' net amounts and computes the TVA on what is left."""
		doc = self.draft(items=[self.line(1000)], apply_discount_on="Grand Total", discount_amount=120)
		f = ml_facture(self.issued(doc))
		self.assertEqual(
			self.totals(f),
			[
				("Total HT", "1,000.00"),
				("Remise", "- 100.00"),
				("Total HT net", "900.00"),
				("Total TVA", "180.00"),
				("Total TTC", "1,080.00"),
			],
		)
		self.assertEqual(self.summary(f), [("20 %", "900.00", "180.00")])

	def test_discount_on_net_total(self):
		doc = self.draft(items=[self.line(1000)], apply_discount_on="Net Total", discount_amount=100)
		f = ml_facture(self.issued(doc))
		self.assertEqual(
			self.totals(f),
			[
				("Total HT", "1,000.00"),
				("Remise", "- 100.00"),
				("Total HT net", "900.00"),
				("Total TVA", "180.00"),
				("Total TTC", "1,080.00"),
			],
		)

	def test_stamp_duty_is_not_tva(self):
		stamp = {
			"charge_type": "On Previous Row Total",
			"row_id": 1,
			"account_head": _other_account(),
			"description": "Droit de timbre",
			"rate": 0.25,
		}
		doc = self.draft(items=[self.line(1000)], taxes=[self.tva(), stamp])
		f = ml_facture(self.issued(doc))
		self.assertEqual(self.summary(f), [("20 %", "1,000.00", "200.00")])
		# One TVA rate: the stamp duty does not add a rate to the line, no TVA column.
		self.assertEqual(f.lines.rows[0].tva, "20 %")
		self.assertFalse(f.lines.show_tva)
		self.assertEqual(
			self.totals(f),
			[
				("Total HT", "1,000.00"),
				("Total TVA", "200.00"),
				("Total TTC", "1,200.00"),
				("Droit de timbre", "3.00"),
				("Total", "1,203.00"),
			],
		)
		self.assertEqual(f.words, "mille deux cent trois dirhams")

	def test_line_opposite_to_the_invoice_keeps_its_sign(self):
		f = ml_facture(self.unsaved([self.line(100, qty=3), self.line(50, qty=-1)]))
		self.assertEqual(
			[(row.qty, row.amount) for row in f.lines.rows], [("3", "300.00"), ("- 1", "- 50.00")]
		)
		self.assertEqual(self.totals(f)[0], ("Total HT", "250.00"))

	def test_foreign_currency(self):
		doc = self.unsaved([self.line(100)], currency="EUR", conversion_rate=10.5)
		doc.set_total_in_words()
		self.assertEqual(
			(doc.in_words, doc.base_in_words), ("cent vingt euros", "mille deux cent soixante dirhams")
		)
		f = ml_facture(doc)
		self.assertEqual(self.summary(f), [("20 %", "100.00", "20.00")])
		self.assertEqual(f.words, "cent vingt euros TTC")
		self.assertEqual(
			f.company_currency,
			"Taux de change : 1 EUR = 10.5 MAD · TVA : 210.00 MAD · Total : 1,260.00 MAD",
		)

	def test_payment_mode_falls_back_on_the_settings(self):
		with patch.object(invoice_print, "default_payment_mode", return_value="Chèque ou virement"):
			f = ml_facture(self.issued(self.draft()))
		self.assertEqual(f.payment.modes, "Chèque ou virement")
		self.assertIn("Mode de règlement :", render(self.issued(self.draft())))

	def test_unsaved_credit_note(self):
		original = self.draft()
		f = ml_facture(self.credit_note(original))
		self.assertEqual(f.title.heading, "Avoir")
		self.assertEqual(f.words_intro, "Arrêté le présent avoir à la somme de")
		self.assertEqual(f.words, "cent vingt dirhams TTC")
		self.assertEqual(self.summary(f), [("20 %", "100.00", "20.00")])
		self.assertEqual(f.lines.rows[0].qty, "1")
		self.assertTrue(all(not row.value.startswith("-") for row in f.totals))
		self.assertEqual(
			f.references[1],
			("Facture d'origine", f"{original.name} du {invoice_print.format_date(original.posting_date)}"),
		)

	def test_saved_credit_note(self):
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		original = self.draft()
		original.submit()
		credit_note = make_return_doc("Sales Invoice", original.name)
		# Dated in the test fiscal year: a CI site has none for today.
		credit_note.set_posting_time = 1
		credit_note.posting_date = original.posting_date
		credit_note.insert()
		f = ml_facture(self.issued(credit_note, "AV-2021-00001"))
		self.assertEqual(self.summary(f), [("20 %", "300.00", "60.00"), ("10 %", "501.00", "50.10")])
		self.assertEqual(
			self.totals(f)[:3], [("Total HT", "801.00"), ("Total TVA", "110.10"), ("Total TTC", "911.10")]
		)
		self.assertEqual([row.qty for row in f.lines.rows], ["3", "2"])

	def test_draft_never_reads_as_an_invoice(self):
		doc = self.draft()
		f = ml_facture(doc)
		self.assertEqual((f.title.heading, f.title.note), ("Brouillon de facture", "sans valeur de facture"))
		self.assertIn("BROUILLON", render(doc))

	def test_print_through_frappe(self):
		doc = self.draft()
		frappe.db.set_single_value("Print Settings", "allow_print_for_draft", 1)
		html = frappe.get_print("Sales Invoice", doc.name, print_format="Facture Maroc", doc=doc)
		self.assertIn("Arrêtée la présente facture à la somme de", html)
		self.assertIn("neuf cent onze dirhams", html)
		self.assertIn('id="footer-html"', html)
		self.assertIn(f"ICE {SELLER['ice']}", html)

	def test_record_text_is_escaped(self):
		doc = self.unsaved(
			[
				self.line(
					100, item_name="<script>alert(1)</script>", description="<img src=x onerror=alert(2)>"
				)
			],
			customer_name="<script>alert(3)</script>",
		)
		html = render(doc)
		self.assertNotIn("<script>alert", html)
		self.assertNotIn("onerror", html)
		self.assertIn("&lt;script&gt;alert(3)", html)

	def test_legal_form_not_repeated(self):
		frappe.db.set_value("Company", COMPANY, "forme_juridique", "Company")
		frappe.clear_document_cache("Company", COMPANY)
		f = ml_facture(self.issued(self.draft()))
		self.assertEqual(f.seller.legal_form, "")

	# Amount in words on the other documents, legal identifiers

	def test_french_words_on_every_path(self):
		for doctype in ("Quotation", "Sales Order", "Delivery Note", "Sales Invoice", "Purchase Order"):
			with self.subTest(doctype=doctype):
				self.assertIsInstance(frappe.new_doc(doctype), FrenchAmountInWords)
		doc = self.draft()
		doc.set_total_in_words()
		self.assertEqual(
			(doc.in_words, doc.base_in_words), ("neuf cent onze dirhams", "neuf cent onze dirhams")
		)

	def test_customer_identifiers_are_kept_on_the_invoice(self):
		frappe.db.set_value(
			"Customer", CUSTOMER, {"identifiant_fiscal": "00000004", "registre_commerce": "00005"}
		)
		doc = self.draft()
		doc.submit()
		frappe.db.set_value(
			"Customer", CUSTOMER, {"ice": "000000000000009", "identifiant_fiscal": "00000008"}
		)
		f = ml_facture(frappe.get_doc("Sales Invoice", doc.name))
		self.assertEqual(f.client.ids, [("ICE", CUSTOMER_ICE), ("IF", "00000004"), ("RC", "00005")])

	def test_older_invoices_get_the_customer_identifiers(self):
		doc = self.draft()
		frappe.db.set_value("Sales Invoice", doc.name, "ice_client", None)
		legal_identifiers.fill_invoice_identifiers()
		self.assertEqual(frappe.db.get_value("Sales Invoice", doc.name, "ice_client"), CUSTOMER_ICE)

	def test_missing_identifiers_warn_on_submit(self):
		frappe.db.set_value("Company", COMPANY, {"ice": None, "taxe_professionnelle": None})
		frappe.db.set_value("Customer", CUSTOMER, {"ice": None, "customer_type": "Company"})
		frappe.clear_document_cache("Company", COMPANY)
		doc = self.draft()
		with patch.object(legal_identifiers.frappe, "msgprint") as msgprint:
			legal_identifiers.warn_missing(doc)
		message = msgprint.call_args.args[0]
		self.assertIn("TP, ICE", message)
		self.assertIn("sans ICE", message)
		self.assertIn("Aucun mode de règlement", message)
		self.assertIn("loi 69-21", message)

	# Branding

	def test_two_brandings(self):
		doc = self.issued(self.draft())
		with apps(with_brand=False):
			plain = render(doc)
		self.assertIn("--accent: #1f2937;", plain)
		self.assertNotIn('class="ml-logo"', plain)

		brand = frappe._dict(
			couleur_principale="#0a7d5a",
			couleur_texte_principale="#fffaf0",
			police="Exemple Sans",
			url_feuille_police="https://fonts.googleapis.com/css2?family=Exemple",
			logo_fond_clair="/assets/exemple/logo.svg",
			couleur_encre="red;}</style><script>",
		)
		real = frappe.get_cached_doc

		def cached_doc(doctype, *args, **kwargs):
			return brand if doctype == invoice_print.BRAND_SETTINGS else real(doctype, *args, **kwargs)

		with (
			apps(with_brand=True),
			patch.object(invoice_print.frappe.db, "exists", return_value=True),
			patch.object(invoice_print.frappe, "get_cached_doc", side_effect=cached_doc),
		):
			branded = render(doc)
			brand.url_feuille_police = "https://fonts.example.com/exemple.css"
			brand.logo_fond_clair = "//example.com/logo.svg"
			other_hosts = invoice_print.brand(COMPANY)
			frappe.db.set_value("Company", COMPANY, "company_logo", "/files/Logo société (1).png")
			frappe.clear_document_cache("Company", COMPANY)
			own_logo = invoice_print.brand(COMPANY).logo
		self.assertIn("--accent: #0a7d5a;", branded)
		self.assertIn('"Exemple Sans"', branded)
		self.assertIn('href="https://fonts.googleapis.com/css2?family=Exemple"', branded)
		self.assertIn('src="/assets/exemple/logo.svg"', branded)
		self.assertNotIn("<script>", branded)
		self.assertIn("--ink: #1f2328;", branded)
		self.assertEqual((other_hosts.font_url, other_hosts.logo), ("", ""))
		self.assertEqual(own_logo, "/files/Logo société (1).png")

	# Golden files

	def test_golden_files(self):
		original = self.draft()
		cases = {"facture_maroc_invoice.html": self.issued(original)}
		cases["facture_maroc_credit_note.html"] = self.credit_note(original)
		bank = frappe._dict(bank="Banque Exemple", label="RIB", number="000 000 0000000000000000 00")
		with (
			patch.object(invoice_print, "format_date", side_effect=lambda d: getdate(d).strftime("%d/%m/%Y")),
			patch.object(invoice_print, "company_address", return_value="1, rue de l'Exemple<br>Ville"),
			patch.object(invoice_print, "bank_account", return_value=bank),
			patch.object(invoice_print, "mentions", return_value="Pénalités de retard : exemple."),
			patch.object(invoice_print, "default_payment_mode", return_value="Chèque ou virement"),
			patch.object(frappe.local, "lang", "en"),
			apps(with_brand=False),
		):
			for filename, doc in cases.items():
				with self.subTest(filename=filename):
					self.check_golden(filename, normalise(render(doc)))

	def check_golden(self, filename, html):
		path = os.path.join(GOLDEN, filename)
		if os.environ.get("ML_UPDATE_GOLDEN"):
			os.makedirs(GOLDEN, exist_ok=True)
			with open(path, "w", encoding="utf-8", newline="\n") as file:
				file.write(html)
		with open(path, encoding="utf-8") as file:
			self.assertEqual(html, file.read(), f"{filename} differs: regenerate with ML_UPDATE_GOLDEN=1")
