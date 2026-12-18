from morocco_localization.tax_templates import fix_tax_descriptions


def execute():
	"""Companies made before the fix (CHW-109): « VAT 20% @ 20.0 » on their tax templates and draft
	documents becomes « TVA 20 % », once."""
	fix_tax_descriptions()
