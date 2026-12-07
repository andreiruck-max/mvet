from importlib import import_module

from django.db import migrations
from apps.purchases.migration_compat import bridge


ORIGINAL = '0011_item_acquisition_components'


class Migration(migrations.Migration):
    replaces = [('purchases', ORIGINAL)]
    dependencies = import_module('apps.purchases.migrations.' + ORIGINAL).Migration.dependencies
    operations = bridge(ORIGINAL)
