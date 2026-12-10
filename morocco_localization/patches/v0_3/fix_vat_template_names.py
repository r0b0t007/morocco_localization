from morocco_localization.tax_templates import fix_template_names


def execute():
	"""Companies made before the fix (CHW-102): their « Morroco VAT » tax templates become
	« Morocco VAT », once."""
	fix_template_names()
