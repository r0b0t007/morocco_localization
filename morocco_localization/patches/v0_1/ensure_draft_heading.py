"""Sites already numbering invoices at validation: drafts print with the DRAFT line (CHW-109)."""

from morocco_localization.invoice_numbering import ensure_draft_heading, is_enabled


def execute():
	if is_enabled():
		ensure_draft_heading()
