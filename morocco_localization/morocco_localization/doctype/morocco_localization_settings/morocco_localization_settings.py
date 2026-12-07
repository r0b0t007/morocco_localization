import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from morocco_localization.default_print import apply_default_print_format, check_format
from morocco_localization.invoice_numbering import (
	COMPANY_PART,
	SETTINGS,
	ensure_draft_heading,
	parse_series,
	series_key,
	series_pattern,
)

SERIES_FIELDS = ("invoice_series", "credit_note_series")


class MoroccoLocalizationSettings(Document):
	def before_import(self):
		# A fixture import deletes the settings and inserts them again: keep what was there, so the
		# lock below also applies to a fixture.
		self.flags.previous = frappe.db.get_singles_dict(SETTINGS)

	def validate(self):
		self.keep_numbering_once_used()
		check_format(self)
		if cint(self.legal_invoice_numbering):
			self.validate_invoice_series()
			self.refuse_recurring_submit()

	def on_update(self):
		# Drafts print with the DRAFT line, the only draft mark of the format builder's layouts.
		if cint(self.legal_invoice_numbering):
			ensure_draft_heading()
		if cint(self.cheque_account_enabled):
			from morocco_localization.cheque_account import setup_all_companies

			frappe.clear_document_cache(self.doctype, self.name)
			setup_all_companies()
		apply_default_print_format()

	def previous(self):
		return self.get_doc_before_save() or (
			frappe._dict(self.flags.previous) if self.flags.previous else None
		)

	def keep_numbering_once_used(self):
		"""Once invoices carry legal numbers, the numbering cannot be turned off or its series changed."""
		before = self.previous()
		if not before or not cint(before.legal_invoice_numbering):
			return
		turned_off = not cint(self.legal_invoice_numbering)
		for field in SERIES_FIELDS:
			if (turned_off or self.get(field) != before.get(field)) and has_numbered_invoices(
				before.get(field)
			):
				frappe.throw(
					_(
						"Des factures portent déjà un numéro de la série {0} : la numérotation ne peut plus "
						"être coupée ni cette série changée."
					).format(before.get(field))
				)

	def validate_invoice_series(self):
		"""Each series parses, and no two series (the draft one included) can share a counter."""
		for field in SERIES_FIELDS:
			parse_series(self.get(field))
		invoice, _digits = series_key(self.invoice_series, "2000-01-01", "X")
		credit_note, _digits = series_key(self.credit_note_series, "2000-01-01", "X")
		if overlaps(invoice, credit_note):
			frappe.throw(_("Les factures et les avoirs doivent avoir des séries de début différent."))

		drafts = frappe.get_meta("Sales Invoice").get_field("naming_series").options or ""
		for draft in [line.strip() for line in drafts.split("\n") if line.strip()]:
			start = draft.split(".", 1)[0]
			if overlaps(start, invoice) or overlaps(start, credit_note):
				frappe.throw(
					_(
						"La série des brouillons {0} commence comme une série de factures. "
						"Donnez aux brouillons un début propre, par exemple BROUILLON-.#####."
					).format(draft)
				)

		# A naming rule names drafts before the naming series, so it could give them a legal-looking name.
		if frappe.db.exists("Document Naming Rule", {"document_type": "Sales Invoice", "disabled": 0}):
			frappe.throw(
				_(
					"Désactivez les règles de nommage des factures de vente : les brouillons gardent un nom provisoire."
				)
			)

		if frappe.db.count("Company") > 1:
			for field in SERIES_FIELDS:
				if COMPANY_PART not in parse_series(self.get(field))[0]:
					frappe.throw(
						_(
							"Avec plusieurs sociétés, chaque série contient .ABBR. : chaque société a sa propre suite."
						)
					)

	def refuse_recurring_submit(self):
		if frappe.db.exists(
			"Auto Repeat", {"reference_doctype": "Sales Invoice", "submit_on_creation": 1, "disabled": 0}
		):
			frappe.throw(
				_(
					"Des factures récurrentes sont validées automatiquement (Auto Repeat). Décochez « Valider à "
					"la création » : chacune doit être validée à la main pour recevoir son numéro."
				)
			)


def has_numbered_invoices(series: str | None) -> bool:
	if not series:
		return False
	return bool(
		frappe.db.sql(
			"select name from `tabSales Invoice` where docstatus > 0 and name regexp %s limit 1",
			series_pattern(series),
		)
	)


def overlaps(first: str, second: str) -> bool:
	"""Two counter keys could produce the same names when one starts with the other."""
	return bool(first and second) and (first.startswith(second) or second.startswith(first))
