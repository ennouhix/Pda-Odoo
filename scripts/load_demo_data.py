import sys
sys.path.insert(0, '/usr/lib/python3/dist-packages')
import odoo
from odoo.tools import config
config.parse_config([
    '-d', 'Odoo_19',
    '--addons-path=/usr/lib/python3/dist-packages/odoo/addons,/mnt/extra-addons',
    '--db_host=db',
    '--db_user=odoo',
    '--db_password=9828bed1d57525ef713d06109309033b'
])

from odoo.modules.registry import Registry
registry = Registry('Odoo_19')
with registry.cursor() as cr:
    env = odoo.api.Environment(cr, 1, {})
    # Delete related records in order
    pos_sessions = env['pos.session'].search([('config_id.hanout_shop_id.code', '=', 'HCS')])
    if pos_sessions:
        pos_sessions.unlink()
        print(f'Deleted {len(pos_sessions)} pos sessions')

    pos_config = env['pos.config'].search([('hanout_shop_id.code', '=', 'HCS')])
    if pos_config:
        pos_config.unlink()
        print(f'Deleted {len(pos_config)} pos configs')

    shop = env['hanout.shop'].search([('code', '=', 'HCS')])
    if shop:
        shop.unlink()
        print('Deleted shop')

    cr.commit()

    # Load the data file manually
    from odoo.tools import convert_file
    convert_file(env, 'hanout_demo', 'data/hanout_demo_data.xml', {}, mode='init', noupdate=True)
    cr.commit()
    print('Data file loaded')