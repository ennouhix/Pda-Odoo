# -*- coding: utf-8 -*-
"""Réapprovisionnement et inventaire rapide au scan d'un magasin hanout."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.pda_base.models.pda_service import PdaError


class HanoutStockOperation(models.Model):
    """Trace une entrée de stock saisie au scan depuis la caisse hanout.

    Le caissier scanne l'article, saisit la quantité, puis valide. Le module
    s'appuie sur le service de scan de ``pda_base`` pour créer le transfert
    interne (réappro) ou l'ajustement d'inventaire, sans dupliquer la
    mécanique Odoo.
    """

    _name = 'hanout.stock.operation'
    _description = "Réapprovisionnement ou inventaire rapide hanout"
    _order = 'create_date desc, id desc'

    name = fields.Char(compute='_compute_name', store=True)
    operation = fields.Selection(
        selection=[('restock', "Réapprovisionnement"), ('inventory', "Inventaire")],
        string="Opération",
        required=True,
        default='restock',
    )
    shop_id = fields.Many2one(
        comodel_name='hanout.shop',
        string="Magasin",
        required=True,
        default=lambda self: self._default_shop_id(),
    )
    company_id = fields.Many2one(
        related='shop_id.company_id',
        string="Société",
        store=True,
        index=True,
        readonly=True,
    )
    barcode = fields.Char(
        string="Code-barres",
        help="Scannez le code-barres de l'article : le produit est renseigné "
             "automatiquement.",
    )
    product_id = fields.Many2one(
        comodel_name='product.product',
        string="Article",
        required=True,
        domain="[('is_storable', '=', True)]",
    )
    product_qty_available = fields.Float(
        related='product_id.qty_available',
        string="Stock actuel",
        readonly=True,
    )
    product_uom_id = fields.Many2one(
        related='product_id.uom_id',
        string="Unité",
        readonly=True,
    )
    quantity = fields.Float(
        string="Quantité",
        digits='Product Unit of Measure',
        default=1.0,
        help="Réappro : quantité à transférer depuis l'entrepôt. "
             "Inventaire : stock réel constaté dans le magasin.",
    )
    source_location_id = fields.Many2one(
        comodel_name='stock.location',
        string="Depuis l'entrepôt",
        domain="[('usage', '=', 'internal')]",
        help="Emplacement d'où part la marchandise (réapprovisionnement).",
    )
    shop_location_id = fields.Many2one(
        comodel_name='stock.location',
        string="Emplacement du magasin",
        domain="[('usage', '=', 'internal')]",
        default=lambda self: self._default_shop_location_id(),
    )
    picking_id = fields.Many2one('stock.picking', string="Transfert", readonly=True, copy=False)
    state = fields.Selection(
        selection=[('draft', "À valider"), ('done', "Validé")],
        string="Statut",
        required=True,
        default='draft',
        readonly=True,
        copy=False,
    )
    date = fields.Datetime(string="Validé le", readonly=True, copy=False)
    user_id = fields.Many2one(
        'res.users',
        string="Saisi par",
        default=lambda self: self.env.user,
        readonly=True,
    )
    note = fields.Text(string="Note")

    # ------------------------------------------------------------------
    # Valeurs par défaut et confort de saisie
    # ------------------------------------------------------------------
    @api.model
    def _default_shop_id(self):
        """Préremplir le magasin quand il n'y en a qu'un."""
        shops = self.env['hanout.shop'].search([], limit=2)
        return shops.id if len(shops) == 1 else False

    @api.model
    def _default_shop_location_id(self):
        """Proposer l'emplacement de stock du magasin par défaut."""
        shop = self.env['hanout.shop'].browse(self._default_shop_id())
        return shop._hanout_stock_location().id if shop else False

    @api.depends('operation', 'shop_id.display_name', 'product_id.display_name')
    def _compute_name(self):
        labels = dict(self._fields['operation'].selection)
        for operation in self:
            parts = [labels.get(operation.operation, '')]
            if operation.shop_id:
                parts.append(operation.shop_id.display_name)
            if operation.product_id:
                parts.append(operation.product_id.display_name)
            operation.name = " — ".join(filter(None, parts))

    @api.onchange('shop_id')
    def _onchange_shop_id(self):
        if not self.shop_id:
            return
        if self.operation == 'restock':
            self.source_location_id = self.shop_id.warehouse_id.lot_stock_id
        self.shop_location_id = self.shop_id._hanout_stock_location()
        self.quantity = self._hanout_current_quantity()

    @api.onchange('operation')
    def _onchange_operation(self):
        if not self.shop_id:
            return
        if self.operation == 'restock':
            self.source_location_id = self.shop_id.warehouse_id.lot_stock_id
        self.shop_location_id = self.shop_id._hanout_stock_location()
        self.quantity = self._hanout_current_quantity()

    @api.onchange('barcode')
    def _onchange_barcode(self):
        """Renseigner l'article à partir du code-barres scanné."""
        barcode = (self.barcode or '').strip()
        if not barcode:
            return
        product = self.env['product.product'].search(
            [('barcode', '=', barcode)], limit=1,
        )
        if not product:
            return {
                'warning': {
                    'title': _("Code-barres inconnu"),
                    'message': _(
                        "Aucun article ne correspond au code-barres %(code)s.",
                        code=barcode,
                    ),
                },
            }
        self.product_id = product
        if not product.is_storable:
            self.product_id = False
            return {
                'warning': {
                    'title': _("Article non stockable"),
                    'message': _(
                        "%(product)s est un consommable ou un service : il "
                        "n'a pas de stock à réapprovisionner ni à inventorier.",
                        product=product.display_name,
                    ),
                },
            }
        if self.operation == 'inventory' and self.shop_location_id:
            self.quantity = self._hanout_current_quantity()
        return None

    def _hanout_current_quantity(self):
        """Stock actuel de l'article à l'emplacement du magasin."""
        self.ensure_one()
        if not self.product_id or not self.shop_location_id:
            return 1.0
        quants = self.env['stock.quant'].search([
            ('product_id', '=', self.product_id.id),
            ('location_id', '=', self.shop_location_id.id),
        ])
        return sum(quants.mapped('quantity'))

    # ------------------------------------------------------------------
    # Enregistrement : le code-barres suffit
    # ------------------------------------------------------------------
    @api.model
    def _hanout_fill_product_from_barcode(self, vals):
        """Compléter ``product_id`` à partir du code-barres saisi.

        Le client web ne déclenche pas toujours l'onchange (validation au
        clavier ou scan direct suivi d'un enregistrement) : on résout donc
        aussi le code-barres côté serveur, pour éviter l'erreur opaque
        « Missing required fields » sur l'article.
        """
        if vals.get('product_id'):
            return
        barcode = (vals.get('barcode') or '').strip()
        if not barcode:
            return
        product = self.env['product.product'].search(
            [('barcode', '=', barcode)], limit=1,
        )
        if not product:
            raise UserError(_(
                "Aucun article ne correspond au code-barres %s.", barcode,
            ))
        if not product.is_storable:
            raise UserError(_(
                "L'article %(product)s n'est pas suivi en stock (consommable "
                "ou service) : il ne peut être ni réapprovisionné ni "
                "inventorié.",
                product=product.display_name,
            ))
        vals['product_id'] = product.id

    @api.model
    def _hanout_fill_locations(self, vals):
        """Compléter les emplacements à partir du magasin.

        Sur une base à plusieurs magasins, les valeurs par défaut ne peuvent
        pas deviner le magasin : on déduit alors l'emplacement du magasin de
        sa fiche, pour que l'enregistrement au scan aboutisse.
        """
        shop = self.env['hanout.shop'].browse(vals.get('shop_id'))
        if not vals.get('shop_location_id') and shop:
            vals['shop_location_id'] = shop._hanout_stock_location().id
        if (
            vals.get('operation', 'restock') == 'restock'
            and not vals.get('source_location_id')
            and shop.warehouse_id
        ):
            vals['source_location_id'] = shop.warehouse_id.lot_stock_id.id

    @api.model_create_multi
    def create(self, vals_list):
        """Accepter un enregistrement saisi au seul code-barres."""
        for vals in vals_list:
            self._hanout_fill_product_from_barcode(vals)
            self._hanout_fill_locations(vals)
        return super().create(vals_list)

    def write(self, values):
        """Résoudre le code-barres quand l'article n'est pas fourni."""
        if 'barcode' in values and 'product_id' not in values:
            values = dict(values)
            self._hanout_fill_product_from_barcode(values)
        return super().write(values)

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def _check_before_apply(self):
        """Vérifier la saisie avant de toucher au stock."""
        self.ensure_one()
        if self.state == 'done':
            raise UserError(_("Cette opération est déjà validée."))
        if not self.product_id:
            raise UserError(_("Scannez ou sélectionnez un article avant de valider."))
        if not self.shop_location_id or self.shop_location_id.usage != 'internal':
            raise UserError(_("Choisissez un emplacement de stock interne pour le magasin."))
        if self.company_id and self.company_id != self.env.company:
            raise UserError(_("Cette opération appartient à une autre société."))
        if not self.product_id.is_storable:
            raise UserError(_(
                "L'article %(product)s n'est pas suivi en stock (consommable "
                "ou service) : il ne peut être ni réapprovisionné ni "
                "inventorié.",
                product=self.product_id.display_name,
            ))
        if self.product_id.tracking != 'none':
            raise UserError(_(
                "L'article %(product)s est suivi par lot ou numéro de série : "
                "utilisez le module de scan complet pour cette entrée.",
                product=self.product_id.display_name,
            ))
        if self.operation == 'restock':
            if self.quantity <= 0:
                raise UserError(_("La quantité à réapprovisionner doit être positive."))
            if not self.source_location_id or self.source_location_id.usage != 'internal':
                raise UserError(_("Choisissez l'emplacement d'entrepôt d'où part la marchandise."))
            if self.source_location_id == self.shop_location_id:
                raise UserError(_(
                    "L'emplacement source et l'emplacement du magasin sont "
                    "identiques : choisissez deux emplacements différents.",
                ))
        elif self.quantity < 0:
            raise UserError(_("Le stock constaté ne peut pas être négatif."))

    def action_apply(self):
        """Valider l'opération et mettre à jour le stock réel."""
        self.ensure_one()
        self._check_before_apply()
        if self.operation == 'restock':
            self._apply_restock()
        else:
            self._apply_inventory()
        self.write({
            'state': 'done',
            'date': fields.Datetime.now(),
            'user_id': self.env.user.id,
        })
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Stock mis à jour"),
                'message': _(
                    "%(product)s : %(qty)s %(uom)s à %(location)s.",
                    product=self.product_id.display_name,
                    qty=self.quantity,
                    uom=self.product_uom_id.name or '',
                    location=self.shop_location_id.display_name,
                ),
                'type': 'success',
            },
        }

    def _apply_restock(self):
        """Créer et valider le transfert entrepôt → magasin."""
        self.ensure_one()
        service = self.env['pda.service']
        try:
            service._check_available_quantity(
                self.product_id, self.source_location_id, self.quantity,
            )
            picking = service._create_and_validate_move(
                self.product_id,
                self.quantity,
                'internal',
                location=self.source_location_id,
                location_dest=self.shop_location_id,
            )
        except PdaError as error:
            raise UserError(error.message) from error
        picking.origin = _("Réappro %s", self.shop_id.display_name)
        self.picking_id = picking

    def _apply_inventory(self):
        """Ajuster le stock du magasin au stock constaté."""
        self.ensure_one()
        service = self.env['pda.service']
        try:
            service._apply_inventory(
                self.product_id, self.shop_location_id, self.quantity,
            )
        except PdaError as error:
            raise UserError(error.message) from error

    def action_new_operation(self):
        """Ouvrir une saisie vierge pour le scan suivant."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Réappro & inventaire"),
            'res_model': 'hanout.stock.operation',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_shop_id': self.shop_id.id,
                'default_operation': self.operation,
            },
        }
