import frappe

from morocco_localization.regions import setup_regions


def execute():
	"""Sites installed before the regions (CHW-109): « Morocco » becomes the group « Maroc » with the
	twelve regions under it, « Rest Of The World » becomes « Reste du monde », once. A site whose
	setup wizard has not run yet gets them from the wizard."""
	if frappe.is_setup_complete():
		setup_regions()
