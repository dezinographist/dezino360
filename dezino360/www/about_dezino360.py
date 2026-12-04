"""About Dezino360 (owner, 3 Dec 2026): what it is, the version, the source code link and the open-source licence
notices the AGPL requires. Reached from the user menu in the CRM and the desk ("About")."""

from dezino360 import __version__
from dezino360.website import SOURCE_URL

no_cache = 1


def get_context(context):
	context.d360_version = __version__
	context.d360_source = SOURCE_URL
	context.no_breadcrumbs = 1
	return context
