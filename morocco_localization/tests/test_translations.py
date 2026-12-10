"""French words ERPNext leaves untranslated (CHW-109)."""

from frappe.tests import IntegrationTestCase
from frappe.translate import get_translations_from_apps


class TestTranslations(IntegrationTestCase):
	def test_company_is_societe(self):
		# Some ERPNext v16 releases have no French « Company »: the client type list showed it in
		# English next to « Individuel » and « Partenariat ». Newer releases say « Société » too.
		self.assertEqual(get_translations_from_apps("fr", ["morocco_localization"]).get("Company"), "Société")
