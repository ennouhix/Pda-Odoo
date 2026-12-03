# -*- coding: utf-8 -*-
"""Contrôleur pour le tableau de bord hanout (page web OWL)."""
from datetime import date, timedelta
from odoo import fields, http
from odoo.http import request


class HanoutDashboardController(http.Controller):

    @http.route('/hanout/dashboard', type='http', auth='user', website=True, sitemap=False)
    def dashboard(self, shop_id=None, **kwargs):
        """Page principale du tableau de bord."""
        # Récupérer les magasins accessibles
        shops = request.env['hanout.shop'].search([('active', '=', True)])
        if not shops:
            return request.render('hanout_gest.DashboardNoShop', {})

        # Si un seul magasin ou shop_id fourni, l'utiliser
        if shop_id:
            shop = request.env['hanout.shop'].browse(int(shop_id))
            if not shop.exists() or shop not in shops:
                shop = shops[0]
        elif len(shops) == 1:
            shop = shops[0]
        else:
            shop = shops[0]  # premier par défaut, l'utilisateur changera via le sélecteur

        # Période par défaut : 7 derniers jours
        today = fields.Date.context_today(request.env.user)
        date_from = today - timedelta(days=6)
        date_to = today

        # Charger les données initiales
        dashboard_model = request.env['hanout.dashboard']
        kpis = dashboard_model.get_kpis(shop.id, date_from, date_to)
        sales_chart = dashboard_model.get_sales_chart(shop.id, days=7)
        top_products = dashboard_model.get_top_products(shop.id, limit=10, days=30)
        expenses_chart = dashboard_model.get_expenses_chart(shop.id, days=30)
        hourly_sales = dashboard_model.get_hourly_sales(shop.id, today)
        payment_mix = dashboard_model.get_payment_mix(shop.id, date_from, date_to)

        values = {
            'shops': shops,
            'current_shop': shop,
            'date_from': date_from,
            'date_to': date_to,
            'kpis': kpis.get('kpis', {}),
            'sales_chart': sales_chart,
            'top_products': top_products,
            'expenses_chart': expenses_chart,
            'hourly_sales': hourly_sales,
            'payment_mix': payment_mix,
        }
        return request.render('hanout_gest.Dashboard', values)

    @http.route('/hanout/dashboard/data', type='jsonrpc', auth='user')
    def dashboard_data(self, shop_id, date_from=None, date_to=None, **kwargs):
        """Endpoint JSON pour rafraîchir les données (filtres date/magasin)."""
        shop = request.env['hanout.shop'].browse(int(shop_id))
        if not shop.exists():
            return {'error': 'Magasin introuvable'}

        today = fields.Date.context_today(request.env.user)
        date_from = fields.Date.from_string(date_from) if date_from else today - timedelta(days=6)
        date_to = fields.Date.from_string(date_to) if date_to else today

        dashboard_model = request.env['hanout.dashboard']
        return {
            'kpis': dashboard_model.get_kpis(shop.id, date_from, date_to).get('kpis', {}),
            'sales_chart': dashboard_model.get_sales_chart(shop.id, days=(date_to - date_from).days + 1),
            'top_products': dashboard_model.get_top_products(shop.id, limit=10, days=30),
            'expenses_chart': dashboard_model.get_expenses_chart(shop.id, days=30),
            'hourly_sales': dashboard_model.get_hourly_sales(shop.id, date_to),
            'payment_mix': dashboard_model.get_payment_mix(shop.id, date_from, date_to),
        }