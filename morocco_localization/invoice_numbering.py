"""Legal invoice numbers, given at validation (CHW-109).

Moroccan invoices are numbered in a continuous sequence, in the order of their dates, with no gap
and no reuse; a mistake on an issued invoice is corrected by a credit note. ERPNext numbers a
document when its draft is first saved, so deleted or abandoned drafts leave holes, and drafts
validated in another order than they were made break the date order.

With "Numéroter les factures à la validation" on (Morocco Localization Settings):

- A draft keeps its provisional name (the Sales Invoice naming series, e.g. BROUILLON-00012).
  A draft handed to a customer is never taken for an invoice: Frappe's two print templates (the
  standard header and the format builder's layouts) print the DRAFT line, kept on in Print
  Settings, and the standard header also says "Brouillon de facture" and "sans valeur de
  facture". A custom Jinja format must show it itself (doc.docstatus == 0).
- On submit it takes the next number of its series. Invoices (debit notes included) and credit
  notes have separate series; the year comes from the invoice date, and .ABBR. gives each
  company its own series: FA-.YYYY.-.##### gives FA-2026-00001, then FA-2027-00001.
- The series row is locked first (one statement, exclusive), then the date is checked against the
  last number of the series, then the number is taken: a refused invoice uses no number, and two
  submits never get the same one.
- Refused: an invoice dated in the future, before the numbering start date, or before the last
  validated invoice of its series; an invoice submitted by Auto Repeat (a failure there is
  committed, which would leave a used number); any invoice that would be submitted under its
  provisional name; an invoice of another company than the last one of a series without .ABBR.
- An invoice with a legal number cannot be cancelled (so never amended or deleted): a credit note
  corrects it. Consolidated POS invoices stay cancellable, as their POS closing needs.
- Not renumbered: opening invoices, data imports and documents flagged `keep_name`. They must
  carry their own number (the legacy one), never a provisional name.

The draft is renamed inside the submit, before anything is posted. Only what a draft can carry
follows the new name: its child rows, the records in DRAFT_REFERENCES (found by an indexed field
and updated by primary key), and the in-memory fields that point to it. frappe.rename_doc is not
used: it updates every link field of the site (unindexed columns, so whole tables locked on each
invoice) and clears the whole site cache.
"""

import re

import frappe
from frappe import _
from frappe.model.naming import getseries
from frappe.model.rename_doc import rename_parent_and_child
from frappe.utils import cint, format_date, getdate, nowdate

SETTINGS = "Morocco Localization Settings"
YEAR_PARTS = {"YYYY": lambda d: f"{d.year:04d}", "YY": lambda d: f"{d.year % 100:02d}"}
COMPANY_PART = "ABBR"
# Frappe's own naming placeholders; ERPNext adds its own through the naming_series_variables hook.
FRAPPE_PARTS = {"MM", "DD", "WW", "JJJ", "timestamp"}

# Records that can point to a draft invoice: (doctype, doctype field, name field).
DRAFT_REFERENCES = (
	("Comment", "reference_doctype", "reference_name"),
	("Communication", "reference_doctype", "reference_name"),
	("Communication Link", "link_doctype", "link_name"),
	("ToDo", "reference_type", "reference_name"),
	("DocShare", "share_doctype", "share_name"),
	("Document Share Key", "reference_doctype", "reference_docname"),
	("Activity Log", "reference_doctype", "reference_name"),
	("Tag Link", "document_type", "document_name"),
	("Document Follow", "ref_doctype", "ref_docname"),
	("View Log", "reference_doctype", "reference_name"),
	("Notification Log", "document_type", "document_name"),
	("Email Queue", "reference_doctype", "reference_name"),
	("File", "attached_to_doctype", "attached_to_name"),
	("Version", "ref_doctype", "docname"),
	("Reminder", "reminder_doctype", "reminder_docname"),
	("Event", "reference_doctype", "reference_docname"),
	("Event Participants", "reference_doctype", "reference_docname"),
	("Workflow Action", "reference_doctype", "reference_name"),
	("Quality Inspection", "reference_type", "reference_name"),
	("Serial and Batch Bundle", "voucher_type", "voucher_no"),
)


def settings():
	return frappe.get_cached_doc(SETTINGS)


def is_enabled() -> bool:
	return bool(cint(settings().legal_invoice_numbering))


def is_exempt(doc) -> bool:
	"""Documents that keep the number they were given (legacy invoices)."""
	return doc.get("is_opening") == "Yes" or bool(frappe.flags.in_import) or bool(doc.flags.keep_name)


def series_of(doc) -> str:
	return settings().credit_note_series if cint(doc.is_return) else settings().invoice_series


def legal_series() -> list[str]:
	return [series for series in (settings().invoice_series, settings().credit_note_series) if series]


def parse_series(series: str) -> tuple[list[str], int]:
	"""The parts before the number, and the number of digits. Throws on a series it cannot use."""
	parts = [part for part in (series or "").split(".") if part]
	if not parts or not re.fullmatch(r"#+", parts[-1]):
		frappe.throw(_("La série {0} doit finir par le numéro, par exemple .#####").format(series))
	head = parts[:-1]
	placeholders = (FRAPPE_PARTS | set(frappe.get_hooks("naming_series_variables") or ())) - {
		*YEAR_PARTS,
		COMPANY_PART,
	}
	for part in head:
		if "#" in part or part in placeholders or part.startswith("{"):
			frappe.throw(
				_("La série {0} ne peut contenir que du texte, l'année (YYYY ou YY) et ABBR.").format(series)
			)
	return head, len(parts[-1])


def series_key(series: str, date, abbr: str) -> tuple[str, int]:
	"""The counter key for an invoice dated `date` (FA-2026-), and the number of digits."""
	head, digits = parse_series(series)
	date = getdate(date)
	key = ""
	for part in head:
		if part in YEAR_PARTS:
			key += YEAR_PARTS[part](date)
		elif part == COMPANY_PART:
			key += abbr
		else:
			key += part
	return key, digits


def series_pattern(series: str) -> str:
	"""Regex matching every number the series can give, any year and company."""
	head, _digits = parse_series(series)
	pattern = "".join(
		r"[0-9]{4}"
		if part == "YYYY"
		else r"[0-9]{2}"
		if part == "YY"
		else ".+"
		if part == COMPANY_PART
		else re.escape(part)
		for part in head
	)
	return f"^{pattern}[0-9]+$"


def has_legal_number(name: str) -> bool:
	return any(re.match(series_pattern(series), name or "") for series in legal_series())


def provisional_prefixes() -> list[str]:
	"""Start of each Sales Invoice naming series option: the names drafts take."""
	options = frappe.get_meta("Sales Invoice").get_field("naming_series").options or ""
	return [start for start in (line.strip().split(".", 1)[0] for line in options.split("\n")) if start]


def is_provisional(name: str) -> bool:
	return any((name or "").startswith(prefix) for prefix in provisional_prefixes())


def before_submit(doc, method=None) -> None:
	"""Sales Invoice: give the draft the next legal number of its series."""
	if not is_enabled() or is_exempt(doc):
		return
	if (doc.flags.updater_reference or {}).get("doctype") == "Auto Repeat":
		frappe.throw(
			_("Une facture récurrente reste en brouillon : validez-la à la main pour lui donner son numéro.")
		)
	check_date_limits(doc)
	abbr = frappe.get_cached_value("Company", doc.company, "abbr")
	key, digits = series_key(series_of(doc), doc.posting_date, abbr)
	current = lock_series(key)
	check_last_invoice(doc, key, current, digits)
	number = key + getseries(key, digits)
	rename_draft(doc, number)


def on_submit(doc, method=None) -> None:
	"""Sales Invoice: never leave a submitted invoice under a provisional name.

	Runs even when a caller skips before_submit (flags.ignore_validate), and for exempt documents
	that came without their legacy number.
	"""
	if is_enabled() and is_provisional(doc.name):
		frappe.throw(
			_(
				"La facture {0} porte encore un nom provisoire et ne peut pas être validée ainsi. "
				"Une facture d'ouverture ou importée garde le numéro de l'ancien système : indiquez-le."
			).format(doc.name)
		)


def before_cancel(doc, method=None) -> None:
	"""Sales Invoice: an invoice with a legal number is corrected by a credit note, never cancelled."""
	if not is_enabled() or cint(doc.get("is_consolidated")) or not has_legal_number(doc.name):
		return
	frappe.throw(
		_("La facture {0} est validée et ne peut pas être annulée. Corrigez-la par un avoir.").format(
			doc.name
		),
		title=_("Annulation impossible"),
	)


STANDARD_HEADINGS = ("Credit Note", "Debit Note")


def standard_headings() -> set[str]:
	"""ERPNext's credit and debit note Print Headings. ERPNext names them in the language of the
	site's setup (_("Credit Note") at install) and sets them on returns the same way: match the
	English names and their translation in the site's and the user's language."""
	langs = {frappe.db.get_default("lang"), frappe.local.lang} - {None}
	return {*STANDARD_HEADINGS} | {_(heading, lang=lang) for heading in STANDARD_HEADINGS for lang in langs}


def before_print(doc, method=None, print_settings=None) -> None:
	"""Sales Invoice: a draft prints as a draft, not as an invoice.

	For formats that render Frappe's standard header (the Standard format, PDFs sent by email with
	it): the heading becomes "Brouillon de facture" (or d'avoir, de note de débit) and the line
	under it "<name> · sans valeur de facture". ERPNext's Credit Note and Debit Note headings give
	way, as the header prefers them; a heading picked by the user (a proforma) is kept, with the
	same line under it. The format builder's layouts ignore all this: see keep_draft_heading.
	The changes stay in memory: printing never saves the document.
	"""
	if not doc.docstatus.is_draft() or not is_enabled():
		return
	if doc.get("select_print_heading") in standard_headings():
		doc.select_print_heading = None
	if cint(doc.is_return):
		doc.print_heading = _("Brouillon d'avoir")
	elif cint(doc.get("is_debit_note")):
		doc.print_heading = _("Brouillon de note de débit")
	else:
		doc.print_heading = _("Brouillon de facture")
	doc.sub_heading = _("{0} · sans valeur de facture").format(doc.name)


def ensure_draft_heading() -> None:
	"""Tick "Always add Draft heading" in Print Settings, saved so that its history shows it."""
	print_settings = frappe.get_single("Print Settings")
	if not cint(print_settings.add_draft_heading):
		print_settings.add_draft_heading = 1
		print_settings.save(ignore_permissions=True)


def keep_draft_heading(doc, method=None) -> None:
	"""Print Settings: the DRAFT line stays on while invoices are numbered at validation.

	The format builder's layouts (ERPNext's Sales Invoice Classic, the default) print no heading
	from before_print: this line is their only draft mark. The setting is site-wide, so drafts of
	every document type keep the line. Only a change to the box is refused, and not in tests
	(Frappe's own print tests turn it off).
	"""
	if (
		is_enabled()
		and not cint(doc.add_draft_heading)
		and doc.has_value_changed("add_draft_heading")
		and not frappe.flags.in_test
	):
		frappe.throw(
			_(
				"Les factures sont numérotées à la validation : tout brouillon (facture, devis, commande, "
				"BL…) s'imprime avec la mention BROUILLON. Gardez « {0} » cochée."
			).format(_(frappe.get_meta("Print Settings").get_label("add_draft_heading"))),
			title=_("Mention brouillon obligatoire"),
		)


def validate_auto_repeat(doc, method=None) -> None:
	"""Auto Repeat: recurring invoices stay drafts, validated by hand."""
	if doc.reference_doctype == "Sales Invoice" and cint(doc.submit_on_creation) and is_enabled():
		frappe.throw(
			_(
				"Les factures récurrentes restent en brouillon : chacune est validée à la main pour "
				"recevoir son numéro."
			)
		)


def check_date_limits(doc) -> None:
	posting_date = getdate(doc.posting_date)
	if posting_date > getdate(nowdate()):
		frappe.throw(
			_("Une facture ne peut pas être validée avec une date future ({0}).").format(
				format_date(posting_date)
			),
			title=_("Date de facture"),
		)
	start = settings().numbering_start_date
	if start and posting_date < getdate(start):
		frappe.throw(
			_("La date {0} est antérieure au début de la numérotation des factures ({1}).").format(
				format_date(posting_date), format_date(start)
			),
			title=_("Date de facture"),
		)


def lock_series(key: str) -> int:
	"""Lock the series row until the transaction ends and return its counter.

	One statement takes the exclusive lock, existing row or not: submits of one series run one at
	a time and cannot deadlock on the upgrade of a shared lock (as INSERT IGNORE then SELECT FOR
	UPDATE would).
	"""
	frappe.db.sql(
		"insert into `tabSeries` (`name`, `current`) values (%s, 0) "
		"on duplicate key update `current` = `current`",
		key,
	)
	return cint(frappe.db.sql("select `current` from `tabSeries` where `name` = %s for update", key)[0][0])


def check_last_invoice(doc, key: str, current: int, digits: int) -> None:
	"""Compare with the last number of the series: same company, and not a later date."""
	if not current:
		return
	last = key + "%0*d" % (digits, current)
	# One row, locking read: it sees the invoice even when committed after this transaction began.
	row = frappe.db.sql(
		"select posting_date, company from `tabSales Invoice` where name = %s lock in share mode",
		last,
		as_dict=True,
	)
	# No row: the counter was set by hand (go-live); the numbering start date covers that case.
	if not row:
		return
	if row[0].company != doc.company:
		frappe.throw(
			_(
				"La série {0} est déjà celle de la société {1}. Ajoutez .ABBR. aux séries "
				"(Morocco Localization Settings) pour que chaque société ait sa propre suite."
			).format(key, row[0].company)
		)
	if getdate(doc.posting_date) < getdate(row[0].posting_date):
		frappe.throw(
			_(
				"La date {0} est antérieure à celle de la dernière facture validée de la série, {1} du {2}. "
				"Les numéros doivent suivre l'ordre des dates."
			).format(format_date(doc.posting_date), last, format_date(row[0].posting_date)),
			title=_("Date de facture"),
		)


def rename_draft(doc, number: str) -> None:
	"""Rename the draft to its legal number inside the submit, before anything is posted."""
	old = doc.name
	if frappe.db.exists(doc.doctype, number):
		frappe.throw(
			_(
				"Le numéro {0} existe déjà. Vérifiez le compteur de la série dans Paramètres de nommage."
			).format(number)
		)
	rename_parent_and_child(doc.doctype, old, number, doc.meta)
	for doctype, type_field, name_field in DRAFT_REFERENCES:
		rename_references(doctype, type_field, name_field, doc.doctype, old, number)
	frappe.db.delete("__global_search", {"doctype": doc.doctype, "name": old})

	# The submit goes on with this document: it saves and posts under the new name.
	doc.name = number
	follow_in_memory(doc, old, number)
	if (doc.doctype, old) in frappe.flags.currently_saving:
		frappe.flags.currently_saving.remove((doc.doctype, old))
		frappe.flags.currently_saving.append((doc.doctype, number))
	frappe.clear_document_cache(doc.doctype, old)
	doc.add_comment("Edit", _("Brouillon {0} validé sous le numéro {1}.").format(old, number))
	# The Desk form that submitted renames itself from the response (frappe.model.sync): it knows
	# the draft by its name, or by a temporary name when it saves and submits a new invoice at once.
	doc.localname = getattr(doc, "localname", None) or old
	# Other open forms of the draft follow through the realtime event.
	frappe.publish_realtime(
		"doc_rename",
		{"doctype": doc.doctype, "old": old, "new": number},
		doctype=doc.doctype,
		docname=old,
		after_commit=True,
	)


def rename_references(doctype, type_field, name_field, target_doctype, old, new) -> None:
	if not frappe.db.table_exists(doctype) or not frappe.db.has_column(doctype, name_field):
		return
	names = frappe.get_all(doctype, filters={type_field: target_doctype, name_field: old}, pluck="name")
	if names:
		table = frappe.qb.DocType(doctype)
		frappe.qb.update(table).set(name_field, new).where(table.name.isin(names)).run()


def follow_in_memory(doc, old: str, new: str) -> None:
	"""Point the document's own fields and child rows at the new name before they are saved."""
	for row in [doc, *doc.get_all_children()]:
		if row is not doc:
			row.parent = new
		for df in row.meta.get_link_fields():
			if df.options == doc.doctype and row.get(df.fieldname) == old:
				row.set(df.fieldname, new)
		for df in row.meta.get_dynamic_link_fields():
			if row.get(df.options) == doc.doctype and row.get(df.fieldname) == old:
				row.set(df.fieldname, new)
