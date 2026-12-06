"""What the "Facture Maroc" print format shows (CHW-104).

ml_facture(doc), a Jinja method, gathers everything the template prints, already formatted, so
that the template stays layout only and the content can be tested without a PDF.

Art. 145 CGI (III) asks an invoice for: the seller's identity, IF, TP and ICE; the invoice number
and date; the customer's name, address and ICE; the goods (nature, quantities, prices); the
amounts before tax, the TVA by rate and the total; the payment method. The seller's RC, legal form
and capital (Code de commerce), the due date (payment delays, law 69-21) and the amount in words
complete it. Free text required by the tenant (late payment penalties...) comes from Morocco
Localization Settings.

Branding, the same format for every tenant: the logo is the company's own (Company > Logo), else
the product logo; the colours and font come from Fake Company Brand Settings when that app is
installed, else neutral defaults. Values that end up in CSS are checked again here.
"""

import html
import re

import frappe
from frappe import _
from frappe.utils import cint, flt, fmt_money, format_date, strip_html
from frappe.utils.html_utils import sanitize_html
from frappe.utils.number_format import NumberFormat

from morocco_localization.amount_in_words import montant_en_lettres

SETTINGS = "Morocco Localization Settings"
BRAND_APP = "fake_company_brand"
BRAND_SETTINGS = "Fake Company Brand Settings"
DEFAULT_BRAND = {
	"accent": "#1f2937",
	"accent_text": "#ffffff",
	"ink": "#1f2328",
	"ink_soft": "#5b6470",
	"font": "",
	"font_url": "",
	"logo": "",
}
COLOR = re.compile(r"#[0-9a-fA-F]{3,8}")
FONT = re.compile(r"[\w \-]{1,60}")
# A logo is a path on the site or an https URL; it is escaped in the template. "//host" (another
# site through the current scheme) is not a path.
LOGO_URL = re.compile(r"(/(?!/)|https://)[^\"'<>\\]+")
# Stylesheets fetched by the PDF renderer on the server: Google Fonts or the site's own files.
FONT_URL = re.compile(r"(https://fonts\.googleapis\.com/|/assets/|/files/)[^\s\"'<>\\]*")


def ml_facture(doc) -> frappe._dict:
	"""Jinja method: the content of a Sales Invoice print."""
	numbers = Numbers(doc)
	kind = invoice_kind(doc)
	amounts = Amounts(doc)
	return frappe._dict(
		kind=kind,
		title=title(doc, kind),
		draft=doc.docstatus == 0,
		cancelled=doc.docstatus == 2,
		currency=doc.currency,
		brand=brand(doc.company),
		seller=seller(doc),
		client=client(doc),
		references=references(doc),
		lines=lines(doc, numbers, amounts),
		tva=tva_summary(doc, numbers, amounts),
		totals=totals(doc, numbers, amounts),
		company_currency=company_currency_line(doc, numbers, amounts),
		words_intro=words_intro(kind),
		words=amounts.words(),
		payment=payment(doc, numbers),
		mentions=mentions(),
	)


def clean_html(text: str | None) -> str:
	"""Record text printed as HTML (an address, a description), always sanitized: without
	always_sanitize, Frappe's sanitize_html returns text that parses as JSON (a quoted string)
	unchanged."""
	return sanitize_html(text or "", always_sanitize=True)


def mentions() -> str:
	"""Free text printed under the amount in words (Morocco Localization Settings)."""
	return (frappe.get_cached_doc(SETTINGS).get("mentions_facture") or "").strip()


# ---- kind and title ----


def words_intro(kind: str) -> str:
	return {
		"invoice": _("Arrêtée la présente facture à la somme de"),
		"credit_note": _("Arrêté le présent avoir à la somme de"),
		"debit_note": _("Arrêtée la présente note de débit à la somme de"),
	}[kind]


def invoice_kind(doc) -> str:
	if cint(doc.get("is_return")):
		return "credit_note"
	if cint(doc.get("is_debit_note")):
		return "debit_note"
	return "invoice"


def title(doc, kind: str) -> frappe._dict:
	"""Heading and the line under it. A draft never reads as an invoice."""
	from morocco_localization.invoice_numbering import standard_headings

	if doc.docstatus == 0:
		heading = {
			"invoice": _("Brouillon de facture"),
			"credit_note": _("Brouillon d'avoir"),
			"debit_note": _("Brouillon de note de débit"),
		}[kind]
		return frappe._dict(heading=heading, number=doc.name, note=_("sans valeur de facture"))
	custom = doc.get("select_print_heading")
	if custom and custom not in standard_headings():
		heading = _(custom)
	else:
		heading = {"invoice": _("Facture"), "credit_note": _("Avoir"), "debit_note": _("Note de débit")}[kind]
	return frappe._dict(heading=heading, number=doc.name, note="")


# ---- parties ----


def brand(company: str) -> frappe._dict:
	values = dict(DEFAULT_BRAND)
	if BRAND_APP in frappe.get_installed_apps() and frappe.db.exists("DocType", BRAND_SETTINGS):
		settings = frappe.get_cached_doc(BRAND_SETTINGS)
		for key, field, pattern in (
			("accent", "couleur_principale", COLOR),
			("accent_text", "couleur_texte_principale", COLOR),
			("ink", "couleur_encre", COLOR),
			("ink_soft", "couleur_encre_secondaire", COLOR),
			("font", "police", FONT),
			("font_url", "url_feuille_police", FONT_URL),
			("logo", "logo_fond_clair", LOGO_URL),
		):
			value = (settings.get(field) or "").strip()
			if value and pattern.fullmatch(value):
				values[key] = value
	logo = (frappe.get_cached_value("Company", company, "company_logo") or "").strip()
	if logo and LOGO_URL.fullmatch(logo):
		values["logo"] = logo
	return frappe._dict(values)


def seller(doc) -> frappe._dict:
	company = frappe.get_cached_doc("Company", doc.company)
	address = doc.get("company_address_display") or company_address(doc.company)
	capital = ""
	if flt(company.get("capital_social")):
		capital = "{} {}".format(
			Numbers(doc, company.default_currency).money(company.capital_social, 2),
			company.default_currency,
		)
	ids = [
		(_("RC"), company.get("registre_commerce")),
		(_("IF"), company.get("identifiant_fiscal")),
		(_("TP"), company.get("taxe_professionnelle")),
		(_("ICE"), company.get("ice")),
		(_("CNSS"), company.get("cnss")),
	]
	return frappe._dict(
		name=company.company_name,
		legal_form=legal_form(company),
		capital=capital,
		address=clean_html(address),
		address_line=one_line(address),
		phone=company.phone_no or "",
		email=company.email or "",
		website=company.website or "",
		ids=[(label, value.strip()) for label, value in ids if (value or "").strip()],
		bank=bank_account(doc.company),
	)


def legal_form(company) -> str:
	"""The legal form, unless the company name already ends with it ("Exemple SARL")."""
	form = (company.get("forme_juridique") or "").strip()
	if form and company.company_name.strip().lower().endswith(form.lower()):
		return ""
	return form


def one_line(address: str | None) -> str:
	"""An address as one line: its lines joined by commas, without HTML."""
	parts = re.split(r"<br\s*/?>|\n", address or "", flags=re.IGNORECASE)
	return ", ".join(text for text in (html.unescape(strip_html(part)).strip(" ,") for part in parts) if text)


def company_address(company: str) -> str:
	"""The seller's primary address, for an invoice that has none. Read without the permission
	checks of ERPNext's get_default_company_address and of get_address_display: the seller's own
	address prints on its invoice for whoever may print it, a customer on the portal included."""
	from frappe.contacts.doctype.address.address import render_address
	from frappe.query_builder import Order

	address = frappe.qb.DocType("Address")
	link = frappe.qb.DocType("Dynamic Link")
	names = (
		frappe.qb.from_(address)
		.join(link)
		.on(link.parent == address.name)
		.select(address.name)
		.where(
			(link.parenttype == "Address")
			& (link.link_doctype == "Company")
			& (link.link_name == company)
			& (address.disabled == 0)
		)
		.orderby(address.is_primary_address, order=Order.desc)
		.orderby(address.creation)
		.limit(1)
		.run(pluck=True)
	)
	return (render_address(names[0], check_permissions=False) or "") if names else ""


def bank_account(company: str) -> frappe._dict | None:
	rows = frappe.get_all(
		"Bank Account",
		filters={"company": company, "is_company_account": 1, "disabled": 0},
		fields=["bank", "iban", "bank_account_no"],
		order_by="is_default desc, creation asc",
		limit=1,
	)
	if not rows or not (rows[0].iban or rows[0].bank_account_no):
		return None
	row = rows[0]
	return frappe._dict(
		bank=row.bank or "", label=_("IBAN") if row.iban else _("RIB"), number=row.iban or row.bank_account_no
	)


def client(doc) -> frappe._dict:
	"""The customer as on the invoice: identifiers copied when it was saved (CHW-103)."""
	ids = [
		(_("ICE"), doc.get("ice_client")),
		(_("IF"), doc.get("identifiant_fiscal_client")),
		(_("RC"), doc.get("registre_commerce_client")),
	]
	return frappe._dict(
		name=doc.customer_name or doc.customer,
		address=clean_html(doc.get("address_display")),
		ids=[(label, value.strip()) for label, value in ids if (value or "").strip()],
	)


def references(doc) -> list[tuple[str, str]]:
	refs = [(_("Date"), format_date(doc.posting_date))]
	if doc.get("due_date") and doc.docstatus != 2 and invoice_kind(doc) != "credit_note":
		refs.append((_("Échéance"), format_date(doc.due_date)))
	if doc.get("return_against"):
		date = frappe.db.get_value("Sales Invoice", doc.return_against, "posting_date")
		original = doc.return_against + (" " + _("du {0}").format(format_date(date)) if date else "")
		refs.append((_("Facture d'origine"), original))
	if doc.get("po_no"):
		po = doc.po_no + (" " + _("du {0}").format(format_date(doc.po_date)) if doc.get("po_date") else "")
		refs.append((_("Votre commande"), po))
	orders = unique(row.get("sales_order") for row in doc.items)
	if orders:
		refs.append((_("Commande"), ", ".join(orders)))
	# The delivery date starts the payment delay (law 69-21): each note with its date.
	notes = unique(row.get("delivery_note") for row in doc.items)
	if notes:
		dates = dict(
			frappe.get_all(
				"Delivery Note",
				filters={"name": ("in", notes)},
				fields=["name", "posting_date"],
				as_list=True,
			)
		)
		refs.append(
			(
				_("Livraison"),
				", ".join(
					name + (" " + _("du {0}").format(format_date(dates[name])) if dates.get(name) else "")
					for name in notes
				),
			)
		)
	return refs


# ---- amounts ----

# Which tax rows are TVA. By account: the TVA collected accounts listed in Morocco Localization
# Settings, else the company's CGNC accounts 4455 (État - TVA facturée). A site with neither keeps
# the old rule, every row "On Net Total" is TVA, and is told on submit (legal_identifiers).
# A TVA row is charged on the net total, so that the TVA splits by rate per line; validate_invoice
# refuses any other charge type, except on the invoice that consolidates POS sales (fixed amounts
# with the POS invoices' details) and on a credit note, which mirrors an issued invoice. Every other
# row (a stamp duty, a fixed charge) is not TVA: it is printed on its own line after the total TTC.
TVA_ACCOUNT_PREFIX = "4455"
TVA_CHARGE_TYPE = "On Net Total"


def tva_accounts(company: str) -> set[str] | None:
	"""The company's TVA collected accounts, or None when none is known (the old rule applies)."""
	listed = [row.account for row in frappe.get_cached_doc(SETTINGS).get("comptes_tva") or []]
	accounts = set()
	if listed:
		accounts = set(
			frappe.get_all("Account", filters={"company": company, "name": ("in", listed)}, pluck="name")
		)
	if not accounts:
		# None listed for this company (another company's may be): its CGNC accounts.
		accounts = set(
			frappe.get_all(
				"Account",
				filters={
					"company": company,
					"is_group": 0,
					"account_number": ("like", TVA_ACCOUNT_PREFIX + "%"),
				},
				pluck="name",
			)
		)
	return accounts or None


def is_tva(tax, accounts: set[str] | None) -> bool:
	if accounts is None:
		return tax.charge_type == TVA_CHARGE_TYPE
	return tax.account_head in accounts


def splits_by_rate(tax) -> bool:
	"""A TVA row whose per-line details give each line its rate: charged on the net total, or the
	fixed amounts of a POS consolidation, which carries the POS invoices' details."""
	return tax.charge_type == TVA_CHARGE_TYPE or (
		tax.charge_type == "Actual" and cint(tax.get("dont_recompute_tax"))
	)


def validate_invoice(doc, method=None) -> None:
	"""Sales Invoice, validate: refuse what the invoice could not print truthfully."""
	accounts = tva_accounts(doc.company)
	for tax in doc.get("taxes") or []:
		if (
			is_tva(tax, accounts)
			and not splits_by_rate(tax)
			and not (cint(doc.get("is_return")) and doc.get("return_against"))
		):
			frappe.throw(
				_(
					"Ligne de taxes {0} : la TVA se calcule sur le total net (« On Net Total »), pour "
					"être imprimée par taux. Des frais refacturés soumis à la TVA s'ajoutent en article."
				).format(tax.idx),
				title=_("TVA"),
			)
	# With discount accounting, ERPNext books the TVA before a Grand Total discount while the
	# invoice charges it after: the TVA declared would differ from the TVA invoiced.
	if (
		flt(doc.get("discount_amount"))
		and doc.get("apply_discount_on") == "Grand Total"
		and not cint(doc.get("is_cash_or_non_trade_discount"))
		and doc.get("additional_discount_account")
		and cint(frappe.db.get_single_value("Selling Settings", "enable_discount_accounting"))
	):
		frappe.throw(
			_(
				"Avec la comptabilisation des remises, appliquez la remise sur le total net : sur le "
				"total TTC, la TVA comptabilisée différerait de la TVA facturée."
			),
			title=_("Remise"),
		)


class Numbers:
	"""Amounts and quantities in the site's number format, without currency symbol.

	`sign` turns a credit note's negative amounts positive; a line opposite to the document (a
	returned deposit on an invoice) keeps its minus."""

	def __init__(self, doc, currency: str | None = None):
		self.format = self.number_format(currency or doc.currency)
		self.decimal = NumberFormat.from_string(self.format).decimal_separator
		self.precision = cint(doc.precision("grand_total")) if hasattr(doc, "precision") else 2
		self.precision = self.precision or 2
		self.sign = -1 if cint(doc.get("is_return")) or flt(doc.get("grand_total")) < 0 else 1

	@staticmethod
	def number_format(currency: str | None) -> str:
		"""The currency's number format, else the site's."""
		return (
			(frappe.get_cached_value("Currency", currency, "number_format") if currency else None)
			or frappe.db.get_default("number_format")
			or "#,###.##"
		)

	def money(self, value, precision: int | None = None) -> str:
		"""Absolute value."""
		precision = self.precision if precision is None else precision
		return fmt_money(abs(flt(value, precision)), precision=precision, format=self.format)

	def price(self, value, precision: int | None = None) -> str:
		"""A unit price: its precision, or up to 4 decimals when it has more (a price HT worked out
		from a price TTC), so that quantity x price gives the amount."""
		precision = self.precision if precision is None else precision
		if abs(flt(value, precision) - flt(value, 9)) < 1e-9:
			return self.money(value, precision)
		text = self.money(value, max(precision, 4))
		if self.decimal and self.decimal in text:
			whole, decimals = text.rsplit(self.decimal, 1)
			text = whole + self.decimal + (decimals.rstrip("0").ljust(precision, "0"))
		return text

	def signed(self, value, precision: int | None = None) -> str:
		precision = self.precision if precision is None else precision
		return ("- " if flt(value, precision) < 0 else "") + self.money(value, precision)

	def amount(self, value, precision: int | None = None) -> str:
		"""A document amount, as the reader expects it: positive on a credit note."""
		return self.signed(flt(value) * self.sign, precision)

	def qty(self, value, precision: int = 3) -> str:
		value = flt(value, precision) * self.sign
		text = fmt_money(abs(value), precision=precision, format=self.format)
		if self.decimal and self.decimal in text:
			text = text.rstrip("0").rstrip(self.decimal)
		return ("- " if value < 0 else "") + text

	def exact(self, value, precision: int) -> str:
		"""A ratio (exchange rate) with the digits it has, up to `precision`."""
		text = f"{abs(flt(value, precision)):.{precision}f}".rstrip("0").rstrip(".")
		return text.replace(".", self.decimal or ".")

	def rate(self, value) -> str:
		text = fmt_money(abs(flt(value, 2)), precision=2, format=self.format)
		if self.decimal and self.decimal in text:
			text = text.rstrip("0").rstrip(self.decimal)
		return text


class Amounts:
	"""Tax figures of the document, in the invoice currency, per line and in total."""

	def __init__(self, doc):
		self.doc = doc
		self.precision = (cint(doc.precision("grand_total")) if hasattr(doc, "precision") else 2) or 2
		taxes = list(doc.get("taxes") or [])
		accounts = tva_accounts(doc.company)
		self.tva_rows = [tax for tax in taxes if is_tva(tax, accounts) and splits_by_rate(tax)]
		# A TVA row that cannot be split by rate (saved before validate_invoice refused it, or the
		# credit note of such an invoice) prints on its own line, with a warning to the user.
		unsplit = [tax for tax in taxes if is_tva(tax, accounts) and not splits_by_rate(tax)]
		if unsplit:
			frappe.msgprint(
				_(
					"Lignes de taxes {0} : TVA non calculée sur le total net, imprimée hors du détail "
					"de la TVA par taux."
				).format(", ".join(str(tax.idx) for tax in unsplit)),
				title=_("TVA"),
				indicator="orange",
			)
		tva = {id(tax) for tax in self.tva_rows}
		self.other_rows = [
			tax for tax in taxes if id(tax) not in tva and flt(tax.tax_amount_after_discount_amount)
		]
		self.inclusive = any(cint(tax.included_in_print_rate) for tax in taxes)
		self.conversion = flt(doc.conversion_rate) or 1
		self.tva_total = sum(flt(tax.tax_amount_after_discount_amount) for tax in self.tva_rows)
		self.other_total = sum(flt(tax.tax_amount_after_discount_amount) for tax in self.other_rows)
		self.discount = flt(doc.get("discount_amount"))
		self.cash_discount = bool(
			self.discount
			and doc.get("apply_discount_on") == "Grand Total"
			and cint(doc.get("is_cash_or_non_trade_discount"))
		)
		self.spread_discount = bool(self.discount and not self.cash_discount)
		self.rounded = bool(
			flt(doc.get("rounding_adjustment"))
			and doc.get("rounded_total")
			and not cint(doc.get("disable_rounded_total"))
		)
		self.payable = flt(doc.rounded_total if self.rounded else doc.grand_total)
		# Total TTC: the net total and its TVA, before other taxes and a cash discount.
		self.ttc = flt(flt(doc.net_total) + self.tva_total, self.precision)
		# The total before rounding as printed: TTC, other taxes, cash discount.
		self.total = flt(
			self.ttc + self.other_total - (self.discount if self.cash_discount else 0), self.precision
		)
		# Rounding: ERPNext's rounding to the unit, and the cent its grand total may carry over
		# the taxes (prices including TVA at several rates), so that every printed line adds up.
		self.adjustment = flt(self.payable - self.total, self.precision)
		# Beyond ERPNext's rounding, at most the few cents of its tolerance on taxes included in the
		# price: anything larger is a figure misread, not rounding.
		carried = self.adjustment - (flt(doc.rounding_adjustment) if self.rounded else 0)
		if abs(carried) > 5 * 10**-self.precision + 1e-9:
			frappe.throw(
				_("Le total imprimé ({0}) ne correspond pas au total de la facture ({1}).").format(
					self.total, flt(doc.grand_total)
				),
				title=_("Totaux"),
			)
		self.estimated = False
		self.rates, self.line_tva = self._line_tva()

	def _details(self):
		"""(item row, tax row, rate, amount in company currency) for each item and tax row.
		Saved documents keep them in item_wise_tax_details; an unsaved one only in memory."""
		saved = self.doc.get("item_wise_tax_details") or []
		if saved:
			items = {row.name: row for row in self.doc.items}
			taxes = {row.name: row for row in self.doc.get("taxes") or []}
			for detail in saved:
				if detail.item_row in items and detail.tax_row in taxes:
					yield items[detail.item_row], taxes[detail.tax_row], flt(detail.rate), flt(detail.amount)
			return
		for detail in self.doc.get("_item_wise_tax_details") or []:
			yield detail.item, detail.tax, flt(detail.rate), flt(detail.amount)

	def _line_tva(self) -> tuple[dict, dict]:
		"""Each line's TVA rate and amount (invoice currency), keyed by id() of the row."""
		rates, amounts = {}, {}
		tva = {id(tax) for tax in self.tva_rows}
		for item, tax, rate, amount in self._details():
			if id(tax) in tva:
				rates[id(item)] = flt(rates.get(id(item))) + rate
				amounts[id(item)] = flt(amounts.get(id(item))) + amount / self.conversion
		if self.tva_rows and not rates and flt(self.tva_total):
			# TVA without item-wise details (a draft from before v16): the rate of the TVA rows on
			# each line. Without TVA either (every line "not applicable"), no rate at all.
			self.estimated = True
			rate = sum(flt(tax.rate) for tax in self.tva_rows)
			rates = {id(item): rate for item in self.doc.items}
		return rates, amounts

	def rate_of(self, row) -> float:
		return flt(self.rates.get(id(row)))

	def line_ht(self, row) -> float:
		"""The line's amount HT before the document discount. With prices including TVA, the net
		amount is after it: the discount ERPNext spread over the line is added back, while the
		invoice has one (ERPNext never clears the field: a copy or an amendment keeps it)."""
		if self.inclusive:
			spread = flt(row.get("distributed_discount_amount")) if self.spread_discount else 0
			return flt(row.net_amount) + spread
		return flt(row.amount)

	def words(self) -> str:
		"""The amount in words: what the customer pays. "TTC" only when it is the total TTC."""
		words = montant_en_lettres(self.payable, self.doc.currency)
		if self.tva_rows and flt(self.payable, self.precision) == flt(self.ttc, self.precision):
			words += " " + _("TTC")
		return words


def lines(doc, numbers: Numbers, amounts: Amounts) -> frappe._dict:
	discounts = {id(row): line_discount(row, numbers, amounts) for row in doc.items}
	show_discount = any(discount for discount, _gross in discounts.values())
	show_tva = len({amounts.rate_of(row) for row in doc.items}) > 1
	out = []
	for row in doc.items:
		# Sanitized again: a document inserted already submitted skips Frappe's sanitizing.
		description = clean_html(row.description)
		if html.unescape(strip_html(description)).strip() == (row.item_name or "").strip():
			description = ""
		discount, price = discounts[id(row)]
		amount = amounts.line_ht(row)
		rate = amounts.rate_of(row)
		out.append(
			frappe._dict(
				code=row.item_code or "",
				name=row.item_name or row.item_code or "",
				description=description,
				qty=numbers.qty(row.qty, cint(row.precision("qty")) or 3),
				uom=row.uom or "",
				price=numbers.price(price, cint(row.precision("rate")) or numbers.precision),
				discount=discount,
				amount=numbers.amount(amount, cint(row.precision("amount")) or numbers.precision),
				number=flt(amount) * numbers.sign,
				tva=(numbers.rate(rate) + " %") if rate else (_("Exonéré") if show_tva else ""),
			)
		)
	return frappe._dict(rows=out, show_discount=show_discount, show_tva=show_tva)


def line_discount(row, numbers: Numbers, amounts: Amounts) -> tuple[str, float]:
	"""The line's discount as printed, and its unit price HT before it.

	ERPNext keeps the discount per unit in discount_amount (price list rate - rate), entered either
	as a percentage or as a value; a rate above the price list (a margin) is no discount. With
	prices including TVA, the unit price printed is the HT one, so the discount is shown as a
	percentage of it."""
	if amounts.inclusive:
		rate = amounts.line_ht(row) / flt(row.qty) if flt(row.qty) else flt(row.net_rate)
	else:
		rate = flt(row.rate)
	per_unit = flt(row.discount_amount)
	if per_unit <= 0:
		return "", rate
	if amounts.inclusive and flt(row.rate):
		per_unit = per_unit * rate / flt(row.rate)
	gross = rate + per_unit
	percentage = flt(row.discount_percentage)
	if percentage:
		return numbers.rate(percentage) + " %", gross
	if amounts.inclusive:
		return numbers.rate(100 * per_unit / gross) + " %", gross
	return _("{0} /u").format(numbers.money(per_unit, cint(row.precision("rate")) or 2)), gross


def tva_summary(doc, numbers: Numbers, amounts: Amounts) -> list[frappe._dict]:
	"""One line per TVA rate: the rate, its base HT and its TVA, in the invoice currency.

	The base is the sum of the lines' net amounts (after the document discount), which add up to
	the net total; ERPNext's item-wise details give each line's rate and tax. The tax of the lines
	is in the company currency, rounded per line: the largest rate takes the difference, at most a
	cent per line, so that the summary adds up to the TVA of the invoice. A larger difference means
	the details do not match the taxes: the invoice is not printed. Lines with no TVA show as
	"Exonéré"; an invoice without TVA rows has no summary."""
	if not amounts.tva_rows:
		return []
	groups: dict[float, list[float]] = {}
	for row in doc.items:
		group = groups.setdefault(amounts.rate_of(row), [0.0, 0.0])
		group[0] += flt(row.net_amount)
		group[1] += flt(amounts.line_tva.get(id(row)))
	taxed = [rate for rate in groups if rate]
	difference = amounts.tva_total - sum(values[1] for values in groups.values())
	if taxed:
		groups[max(taxed)][1] += difference
		unit = 10**-amounts.precision
		tolerance = len(doc.items) * unit * max(1, 1 / amounts.conversion) + unit / 2
		if not amounts.estimated and abs(difference) > tolerance:
			frappe.throw(
				_("La TVA par ligne ({0}) ne correspond pas au total de la TVA ({1}).").format(
					numbers.money(amounts.tva_total - difference), numbers.money(amounts.tva_total)
				),
				title=_("TVA"),
			)
	return [
		frappe._dict(
			label=_("TVA"),
			rate=(numbers.rate(rate) + " %") if rate else _("Exonéré"),
			base=numbers.amount(base),
			amount=numbers.amount(amount) if rate else "",
			base_number=flt(base) * numbers.sign,
			number=flt(amount) * numbers.sign if rate else 0.0,
		)
		for rate, (base, amount) in sorted(groups.items(), reverse=True)
	]


def totals(doc, numbers: Numbers, amounts: Amounts) -> list[frappe._dict]:
	"""Total HT, discount, TVA, TTC, other taxes, rounding and advances, each line adding up."""
	half = 10**-amounts.precision / 2

	def line(label, value, strong=False):
		return frappe._dict(
			label=label, value=numbers.amount(value), number=flt(value) * numbers.sign, strong=strong
		)

	lines_total = sum(amounts.line_ht(row) for row in doc.items)
	out = [line(_("Total HT"), lines_total)]
	discount_ht = lines_total - flt(doc.net_total)
	if not amounts.cash_discount and abs(discount_ht) >= half:
		out.append(line(_("Remise"), -discount_ht))
		out.append(line(_("Total HT net"), doc.net_total))
	if amounts.tva_rows:
		out.append(line(_("Total TVA"), amounts.tva_total))
	payable_row = line(_("Total TTC"), amounts.ttc)
	out.append(payable_row)
	for tax in amounts.other_rows:
		out.append(line(tax.description or tax.account_head, tax.tax_amount_after_discount_amount))
	if amounts.cash_discount:
		out.append(line(_("Escompte"), -amounts.discount))
	if amounts.other_rows or amounts.cash_discount:
		payable_row = line(_("Total"), amounts.total)
		out.append(payable_row)
	if abs(amounts.adjustment) >= half:
		out.append(line(_("Arrondi"), amounts.adjustment))
		payable_row = line(_("Net à payer"), amounts.payable)
		out.append(payable_row)
	payable_row.strong = True
	if numbers.sign > 0:
		out.extend(settlement(doc, amounts, line, half))
	return out


def settlement(doc, amounts: Amounts, line, half: float) -> list[frappe._dict]:
	"""What the invoice already counts as paid, and what is left: the same sum as ERPNext's
	outstanding amount when the invoice is submitted, in the invoice currency. Advances are in the
	receivable account's currency when it is not the invoice's."""
	advance = flt(doc.get("total_advance"))
	if (doc.get("party_account_currency") or doc.currency) != doc.currency:
		advance = flt(advance / amounts.conversion, amounts.precision)
	write_off = flt(doc.get("write_off_amount"))
	# Paid at the till (POS payments, loyalty points), less the change given back.
	paid = flt(doc.get("paid_amount")) - flt(doc.get("change_amount"))
	if max(abs(advance), abs(write_off), abs(paid)) < half:
		return []
	out = []
	if abs(advance) >= half:
		out.append(line(_("Acomptes déduits"), -advance))
	if abs(write_off) >= half:
		out.append(line(_("Écart de règlement"), -write_off))
	if abs(paid) >= half:
		out.append(line(_("Réglé"), -paid))
	out.append(line(_("Reste à payer"), flt(amounts.payable - advance - write_off - paid, amounts.precision)))
	return out


def company_currency_line(doc, numbers: Numbers, amounts: Amounts) -> str:
	"""For an invoice in a foreign currency: the exchange rate, the TVA and the total in the
	company currency, in which TVA is declared. The total is the one booked to the customer."""
	currency = frappe.get_cached_value("Company", doc.company, "default_currency")
	if not currency or doc.currency == currency:
		return ""
	base = Numbers(doc, currency)
	tva = sum(flt(tax.base_tax_amount_after_discount_amount) for tax in amounts.tva_rows)
	total = (
		doc.base_rounded_total if amounts.rounded and doc.get("base_rounded_total") else doc.base_grand_total
	)
	return _("Taux de change : 1 {0} = {1} {2} · TVA : {3} {2} · Total : {4} {2}").format(
		doc.currency,
		base.exact(doc.conversion_rate, 6),
		currency,
		base.amount(tva),
		base.amount(total),
	)


def payment(doc, numbers: Numbers) -> frappe._dict:
	"""Payment terms and method. Without a method on the payment schedule (or the POS payments),
	the default of Morocco Localization Settings is printed."""
	schedule = doc.get("payment_schedule") or []
	modes = unique(
		[row.mode_of_payment for row in schedule]
		+ [row.mode_of_payment for row in doc.get("payments") or [] if flt(row.amount)]
	)
	rows = []
	if len(schedule) > 1:
		rows = [
			frappe._dict(
				date=format_date(row.due_date),
				amount=numbers.amount(row.payment_amount),
				mode=row.mode_of_payment or "",
			)
			for row in schedule
		]
	return frappe._dict(
		terms=doc.get("payment_terms_template") or "",
		modes=", ".join(modes) or default_payment_mode(),
		schedule=rows,
	)


def default_payment_mode() -> str:
	return (frappe.get_cached_doc(SETTINGS).get("mode_reglement_defaut") or "").strip()


def unique(values) -> list[str]:
	seen = []
	for value in values:
		if value and value not in seen:
			seen.append(value)
	return seen
