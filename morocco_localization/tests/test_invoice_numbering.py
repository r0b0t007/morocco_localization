"""Legal invoice numbers given at validation (CHW-109).

Fictional data: an isolated company, customer and service item; invoices dated 2021 and 2022 with
series of their own (TFA-, TAV-), so they never meet real ones. The settings are mocked, never
saved: a saved copy would reach the shared cache of the site while the tests run.
"""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from morocco_localization import invoice_numbering
from morocco_localization.invoice_numbering import (
	DRAFT_REFERENCES,
	SETTINGS,
	check_date_limits,
	follow_in_memory,
	validate_auto_repeat,
)

COMPANY = "_Test LN Company"
ABBR = "TLN"
OTHER_COMPANY = "_Test LN Other Company"
CUSTOMER = "_Test LN Customer"
ITEM = "_Test LN Service"
PRICE_LIST = "_Test LN Price List"
INVOICES = "TFA-.ABBR.-.YYYY.-.####"
CREDIT_NOTES = "TAV-.ABBR.-.YYYY.-.####"
SAVEPOINT = "test_invoice_numbering"


def _ensure(doctype, name, values):
	if not frappe.db.exists(doctype, name):
		frappe.get_doc({"doctype": doctype, **values}).insert(ignore_permissions=True)


def _ensure_fiscal_year(year: int, company: str) -> None:
	start, end = f"{year}-01-01", f"{year}-12-31"
	fiscal_year = frappe.db.get_value(
		"Fiscal Year", {"year_start_date": ("<=", start), "year_end_date": (">=", end)}, "name"
	)
	if not fiscal_year:
		frappe.get_doc(
			{
				"doctype": "Fiscal Year",
				"year": f"_Test LN FY {year}",
				"year_start_date": start,
				"year_end_date": end,
			}
		).insert(ignore_permissions=True)
		return
	# A fiscal year limited to some companies does not cover the test company: add it.
	fiscal_year_doc = frappe.get_doc("Fiscal Year", fiscal_year)
	companies = [row.company for row in fiscal_year_doc.companies]
	if companies and company not in companies:
		fiscal_year_doc.append("companies", {"company": company})
		fiscal_year_doc.save(ignore_permissions=True)


def _ensure_company(name: str, abbr: str) -> None:
	_ensure(
		"Company",
		name,
		{
			"company_name": name,
			"abbr": abbr,
			"default_currency": frappe.db.get_value("Currency", "MAD", "name")
			or frappe.db.get_value("Currency", {"enabled": 1}, "name"),
			"country": frappe.db.get_value("Country", "Morocco", "name")
			or frappe.db.get_value("Country", {}, "name"),
		},
	)
	for year in (2021, 2022):
		_ensure_fiscal_year(year, name)


def _ensure_records() -> None:
	# A fresh site (CI) skips the setup wizard: create what a company and an invoice expect.
	_ensure("Warehouse Type", "Transit", {"name": "Transit"})
	_ensure("Party Type", "Customer", {"party_type": "Customer", "account_type": "Receivable"})
	_ensure_company(COMPANY, ABBR)
	_ensure_company(OTHER_COMPANY, "TLO")
	_ensure("UOM", "_Test LN Unit", {"uom_name": "_Test LN Unit"})
	item_group = frappe.db.get_value("Item Group", {"is_group": 1}, "name")
	if not item_group:
		item_group = (
			frappe.get_doc({"doctype": "Item Group", "item_group_name": "_Test LN Items", "is_group": 1})
			.insert(ignore_permissions=True)
			.name
		)
	_ensure(
		"Item",
		ITEM,
		{"item_code": ITEM, "item_group": item_group, "stock_uom": "_Test LN Unit", "is_stock_item": 0},
	)
	_ensure("Customer", CUSTOMER, {"customer_name": CUSTOMER})
	_ensure(
		"Price List",
		PRICE_LIST,
		{
			"price_list_name": PRICE_LIST,
			"selling": 1,
			"currency": frappe.db.get_value("Company", COMPANY, "default_currency"),
		},
	)


def invoice(
	posting_date="2021-03-10", is_return=0, return_against=None, company=COMPANY, set_name=None, **fields
):
	qty = -1 if is_return else 1
	return frappe.get_doc(
		{
			"doctype": "Sales Invoice",
			"company": company,
			"customer": CUSTOMER,
			# A fresh site defaults to another currency: invoice in the company's.
			"currency": frappe.get_cached_value("Company", company, "default_currency"),
			"conversion_rate": 1,
			"selling_price_list": PRICE_LIST,
			"price_list_currency": frappe.get_cached_value("Company", company, "default_currency"),
			"plc_conversion_rate": 1,
			"set_posting_time": 1,
			"posting_date": posting_date,
			"due_date": posting_date,
			"is_return": is_return,
			"return_against": return_against,
			"items": [{"item_code": ITEM, "qty": qty, "rate": 100}],
			**fields,
		}
	).insert(set_name=set_name)


def submitted(posting_date="2021-03-10", **kwargs):
	doc = invoice(posting_date, **kwargs)
	doc.submit()
	return doc


def opening_items(company=COMPANY):
	# As the Opening Invoice Creation Tool does: income to the temporary opening account.
	account = frappe.db.get_value("Account", {"company": company, "account_type": "Temporary"}, "name")
	return [{"item_code": ITEM, "qty": 1, "rate": 100, "income_account": account}]


class TestInvoiceNumbering(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_ensure_records()

	def setUp(self):
		super().setUp()
		frappe.db.savepoint(SAVEPOINT)
		self.settings = frappe._dict(
			legal_invoice_numbering=1,
			invoice_series=INVOICES,
			credit_note_series=CREDIT_NOTES,
			numbering_start_date=None,
		)
		patcher = patch.object(invoice_numbering, "settings", return_value=self.settings)
		patcher.start()
		self.addCleanup(patcher.stop)

	def tearDown(self):
		frappe.db.rollback(save_point=SAVEPOINT)
		super().tearDown()

	def settings_doc(self, **values):
		"""Unsaved settings, as they would be saved after `previous`."""
		doc = frappe.get_doc(SETTINGS)
		doc.update({**self.settings, **values})
		doc.flags.previous = dict(self.settings)
		return doc

	# Numbering

	def test_draft_keeps_its_provisional_name(self):
		self.assertFalse(invoice().name.startswith("TFA-"))

	def test_validation_gives_the_next_number(self):
		first = submitted()
		second = submitted()
		self.assertEqual((first.name, second.name), ("TFA-TLN-2021-0001", "TFA-TLN-2021-0002"))

	def test_credit_notes_have_their_own_series(self):
		original = submitted()
		credit_note = submitted(is_return=1, return_against=original.name)
		self.assertEqual(credit_note.name, "TAV-TLN-2021-0001")
		self.assertEqual(submitted().name, "TFA-TLN-2021-0002")

	def test_year_comes_from_the_invoice_date(self):
		self.assertEqual(submitted("2021-12-31").name, "TFA-TLN-2021-0001")
		self.assertEqual(submitted("2022-01-02").name, "TFA-TLN-2022-0001")

	def test_drafts_validated_out_of_order_still_number_in_order(self):
		early, late = invoice(), invoice()
		late.submit()
		early.submit()
		self.assertEqual((late.name, early.name), ("TFA-TLN-2021-0001", "TFA-TLN-2021-0002"))

	def test_each_company_has_its_own_series(self):
		self.assertEqual(submitted().name, "TFA-TLN-2021-0001")
		self.assertEqual(submitted(company=OTHER_COMPANY).name, "TFA-TLO-2021-0001")

	def test_a_series_without_abbr_stays_with_one_company(self):
		self.settings.invoice_series = "TFA-.YYYY.-.####"
		submitted()
		with self.assertRaises(frappe.ValidationError):
			submitted(company=OTHER_COMPANY)

	# What follows the new name

	def test_records_follow_the_new_name(self):
		draft = invoice()
		old = draft.name
		frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "test-ln.txt",
				"content": b"test",
				"attached_to_doctype": "Sales Invoice",
				"attached_to_name": old,
			}
		).insert(ignore_permissions=True)
		draft.add_comment("Comment", "Test")
		frappe.get_doc(
			{
				"doctype": "ToDo",
				"description": "Test",
				"reference_type": "Sales Invoice",
				"reference_name": old,
			}
		).insert(ignore_permissions=True)
		draft.submit()
		self.assertFalse(frappe.db.exists("Sales Invoice", old))
		self.assertEqual(frappe.db.get_value("Sales Invoice Item", {"parent": draft.name}, "item_code"), ITEM)
		self.assertTrue(frappe.db.exists("GL Entry", {"voucher_no": draft.name}))
		self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": old}))
		for doctype, field in (
			("File", "attached_to_name"),
			("Comment", "reference_name"),
			("ToDo", "reference_name"),
		):
			self.assertFalse(frappe.db.exists(doctype, {field: old}), doctype)
			self.assertTrue(frappe.db.exists(doctype, {field: draft.name}), doctype)

	def test_fields_holding_the_draft_name_follow_in_memory(self):
		draft = invoice()
		old = draft.name
		row = draft.append(
			"tax_withholding_entries", {"taxable_doctype": "Sales Invoice", "taxable_name": old}
		)
		follow_in_memory(draft, old, "TFA-TLN-2021-9999")
		self.assertEqual((row.parent, row.taxable_name), ("TFA-TLN-2021-9999", "TFA-TLN-2021-9999"))

	def test_draft_references_exist(self):
		for doctype, type_field, name_field in DRAFT_REFERENCES:
			self.assertTrue(frappe.db.has_column(doctype, type_field), doctype)
			self.assertTrue(frappe.db.has_column(doctype, name_field), doctype)

	def test_form_learns_the_new_name(self):
		draft = invoice()
		old = draft.name
		draft.submit()
		self.assertEqual(draft.localname, old)
		# A form that saves and submits a new invoice at once knows it by a temporary name.
		new = invoice()
		new.localname = "new-sales-invoice-1"
		new.submit()
		self.assertEqual(new.localname, "new-sales-invoice-1")

	# Refusals

	def test_invoice_dated_before_the_last_one_is_refused(self):
		submitted("2021-03-10")
		backdated = invoice("2021-03-09")
		frappe.db.savepoint("before_submit")
		with self.assertRaises(frappe.ValidationError):
			backdated.submit()
		# A request rolls the whole submit back.
		frappe.db.rollback(save_point="before_submit")
		self.assertEqual(submitted("2021-03-10").name, "TFA-TLN-2021-0002")

	def test_refused_date_uses_no_number(self):
		submitted("2021-03-10")
		with self.assertRaises(frappe.ValidationError):
			invoice("2021-03-09").submit()
		# Refused before the number was taken: even without a rollback, the counter did not move.
		current = frappe.db.sql("select `current` from `tabSeries` where `name` = %s", "TFA-TLN-2021-")
		self.assertEqual(current[0][0], 1)

	def test_future_date_is_refused(self):
		with self.assertRaisesRegex(frappe.ValidationError, "future"):
			check_date_limits(frappe._dict(posting_date=add_days(nowdate(), 1)))

	def test_date_before_the_numbering_start_is_refused(self):
		self.settings.numbering_start_date = "2021-03-01"
		with self.assertRaisesRegex(frappe.ValidationError, "début de la numérotation"):
			check_date_limits(frappe._dict(posting_date="2021-02-28"))

	def test_validated_invoice_cannot_be_cancelled(self):
		doc = submitted()
		with self.assertRaises(frappe.ValidationError):
			doc.cancel()

	def test_invoice_submitted_by_auto_repeat_is_refused(self):
		doc = invoice()
		doc.flags.updater_reference = {"doctype": "Auto Repeat", "docname": "x"}
		with self.assertRaises(frappe.ValidationError):
			doc.submit()

	def test_recurring_invoices_cannot_submit_on_creation(self):
		repeat = frappe._dict(reference_doctype="Sales Invoice", submit_on_creation=1)
		with self.assertRaises(frappe.ValidationError):
			validate_auto_repeat(repeat)

	# Print

	def test_draft_prints_as_a_draft(self):
		draft = invoice()
		html = frappe.get_print("Sales Invoice", draft.name, "Standard", doc=draft, no_letterhead=1)
		self.assertIn("Brouillon de facture", html)
		self.assertIn(f"{draft.name} · sans valeur de facture", html)

	def test_turning_numbering_on_makes_builder_formats_print_the_draft_line(self):
		# ERPNext's builder layout ignores the heading: the DRAFT line is its draft mark.
		frappe.db.set_single_value("Print Settings", "add_draft_heading", 0)
		self.settings_doc().run_method("on_update")
		self.assertEqual(frappe.db.get_single_value("Print Settings", "add_draft_heading"), 1)
		draft = invoice()
		html = frappe.get_print(
			"Sales Invoice", draft.name, "Sales Invoice Classic", doc=draft, no_letterhead=1
		)
		self.assertIn('document-status="draft"', html)

	def test_numbering_off_leaves_print_settings_alone(self):
		frappe.db.set_single_value("Print Settings", "add_draft_heading", 0)
		self.settings_doc(legal_invoice_numbering=0).run_method("on_update")
		self.assertEqual(frappe.db.get_single_value("Print Settings", "add_draft_heading"), 0)

	def test_draft_line_cannot_be_turned_off(self):
		frappe.db.set_single_value("Print Settings", "add_draft_heading", 1)
		print_settings = frappe.get_doc("Print Settings")
		print_settings.add_draft_heading = 0
		# Allowed in tests (Frappe's own print tests turn it off): check as outside of them.
		with patch.dict(frappe.flags, {"in_test": False}):
			with self.assertRaisesRegex(frappe.ValidationError, "BROUILLON"):
				print_settings.save()

	def test_draft_line_can_be_turned_off_without_numbering(self):
		self.settings.legal_invoice_numbering = 0
		frappe.db.set_single_value("Print Settings", "add_draft_heading", 1)
		print_settings = frappe.get_doc("Print Settings")
		print_settings.add_draft_heading = 0
		with patch.dict(frappe.flags, {"in_test": False}):
			print_settings.save()

	def test_draft_credit_note_prints_as_a_draft(self):
		original = submitted()
		draft = invoice(is_return=1, return_against=original.name)
		# make_return gives credit notes this heading; the header would prefer it.
		draft.select_print_heading = "Credit Note"
		draft.run_method("before_print", frappe._dict())
		self.assertIsNone(draft.select_print_heading)
		self.assertEqual(draft.print_heading, "Brouillon d'avoir")

	def test_draft_credit_note_heading_in_the_site_language_gives_way(self):
		# A site set up in French has ERPNext's credit note heading under its French name.
		original = submitted()
		draft = invoice(is_return=1, return_against=original.name)
		# A fresh CI site has no compiled translations: give the French name here.
		french = {"Credit Note": "Note de crédit", "Debit Note": "Note de débit"}

		def translate(message, lang=None, context=None):
			return french.get(message, message) if lang == "fr" else message

		draft.select_print_heading = "Note de crédit"
		with (
			patch.object(frappe.db, "get_default", return_value="fr"),
			patch.object(invoice_numbering, "_", side_effect=translate),
		):
			draft.run_method("before_print", frappe._dict())
		self.assertIsNone(draft.select_print_heading)

	def test_draft_keeps_a_heading_picked_by_the_user(self):
		draft = invoice()
		draft.select_print_heading = "Facture proforma"
		draft.run_method("before_print", frappe._dict())
		self.assertEqual(draft.select_print_heading, "Facture proforma")
		self.assertEqual(draft.sub_heading, f"{draft.name} · sans valeur de facture")

	def test_validated_invoice_prints_its_heading(self):
		doc = submitted()
		doc.run_method("before_print", frappe._dict())
		self.assertFalse(doc.get("print_heading"))
		self.assertNotIn("Brouillon", frappe.get_print("Sales Invoice", doc.name, doc=doc, no_letterhead=1))

	def test_off_prints_drafts_as_erpnext_does(self):
		self.settings.legal_invoice_numbering = 0
		draft = invoice()
		draft.run_method("before_print", frappe._dict())
		self.assertFalse(draft.get("print_heading"))

	# Legacy invoices

	def test_opening_invoice_keeps_its_legacy_number_and_can_be_cancelled(self):
		doc = invoice(is_opening="Yes", items=opening_items(), set_name="TLEGACY-0042")
		doc.submit()
		self.assertEqual(doc.name, "TLEGACY-0042")
		doc.cancel()

	def test_opening_invoice_without_its_legacy_number_is_refused(self):
		doc = invoice(is_opening="Yes", items=opening_items())
		with self.assertRaises(frappe.ValidationError):
			doc.submit()

	def test_off_keeps_erpnext_numbering(self):
		self.settings.legal_invoice_numbering = 0
		doc = invoice()
		name = doc.name
		doc.submit()
		self.assertEqual(doc.name, name)

	# Settings

	def test_numbering_cannot_be_turned_off_once_used(self):
		submitted()
		with self.assertRaises(frappe.ValidationError):
			self.settings_doc(legal_invoice_numbering=0).validate()

	def test_series_cannot_change_once_used(self):
		submitted()
		with self.assertRaises(frappe.ValidationError):
			self.settings_doc(invoice_series="TFB-.ABBR.-.YYYY.-.####").validate()

	def test_settings_refuse_a_series_without_a_number(self):
		with self.assertRaises(frappe.ValidationError):
			self.settings_doc(invoice_series="TFA-.ABBR.-.YYYY.").validate()

	def test_settings_refuse_series_that_share_a_counter(self):
		with self.assertRaises(frappe.ValidationError):
			self.settings_doc(credit_note_series="TFA-.ABBR.-.YYYY.-A.####").validate()

	def test_settings_refuse_a_month_in_the_series(self):
		with self.assertRaises(frappe.ValidationError):
			self.settings_doc(invoice_series="TFA-.ABBR.-.YY..MM.-.####").validate()

	def test_settings_refuse_a_naming_rule_on_invoices(self):
		frappe.get_doc(
			{
				"doctype": "Document Naming Rule",
				"document_type": "Sales Invoice",
				"prefix": "TNR-",
				"prefix_digits": 3,
			}
		).insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			self.settings_doc().validate()

	def test_settings_refuse_one_series_for_several_companies(self):
		with self.assertRaises(frappe.ValidationError):
			self.settings_doc(invoice_series="TFA-.YYYY.-.####").validate()
