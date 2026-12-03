# -*- coding: utf-8 -*-
"""Réception guidée d'une commande fournisseur, au scan, pour un hanout."""
from odoo import _, api, Command, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class HanoutReceipt(models.TransientModel):
    """Écran simplifié de réception : articles attendus, scan et quantités.

    Les quantités reçues démarrent à zéro : le caissier scanne les cartons
    reçus, les saisit manuellement, ou clique « Tout recevoir » pour tout
    remplir d'un coup. Il ajuste ensuite les quantités réellement livrées,
    puis valide. Odoo enregistre la réception et crée automatiquement un
    reliquat si la livraison est partielle.
    """

    _name = 'hanout.receipt'
    _description = "Réception guidée d'une commande fournisseur"

    picking_id = fields.Many2one(
        comodel_name='stock.picking',
        string="Réception",
        required=True,
        domain="[('picking_type_code', '=', 'incoming'), "
               "('state', 'not in', ['done', 'cancel'])]",
    )
    shop_id = fields.Many2one(
        related='picking_id.hanout_shop_id',
        string="Magasin",
        readonly=True,
    )
    partner_id = fields.Many2one(
        related='picking_id.partner_id',
        string="Fournisseur",
        readonly=True,
    )
    origin = fields.Char(
        related='picking_id.origin',
        string="Commande",
        readonly=True,
    )
    barcode = fields.Char(
        string="Code-barres",
        help="Scannez un article de la commande : sa quantité reçue augmente "
             "de 1.",
    )
    manual_product_id = fields.Many2one(
        comodel_name='product.product',
        string="Article (saisie manuelle)",
        domain="[('id', 'in', manual_product_ids)]",
        help="Choisissez un article de la commande pour saisir sa quantité "
             "reçue sans scanner son code-barres. La recherche accepte le "
             "nom ou la référence de l'article.",
    )
    manual_product_ids = fields.Many2many(
        comodel_name='product.product',
        compute='_compute_manual_product_ids',
        string="Articles de la réception",
    )
    manual_quantity = fields.Float(
        string="Quantité reçue (saisie manuelle)",
        digits='Product Unit of Measure',
        default=1.0,
    )
    line_ids = fields.One2many(
        comodel_name='hanout.receipt.line',
        inverse_name='receipt_id',
        string="Articles à recevoir",
    )
    note = fields.Text(string="Note")

    @api.model_create_multi
    def create(self, vals_list):
        """Créer l'écran avec une ligne par article attendu.

        L'assistant est enregistré dès son ouverture : les lignes existent en
        base et sont ensuite modifiées (et non recréées à chaque sauvegarde),
        ce qui leur permet de conserver leur mouvement de stock. La quantité
        reçue démarre à zéro : le scan et la saisie manuelle l'incrémentent,
        et « Tout recevoir » la remplit.
        """
        receipts = super().create(vals_list)
        for receipt in receipts:
            if receipt.picking_id and not receipt.line_ids:
                receipt.line_ids = [
                    Command.create({
                        'move_id': move.id,
                        'quantity': 0.0,
                    })
                    for move in receipt.picking_id.move_ids.filtered(
                        lambda move: move.state not in ('done', 'cancel')
                        and move.product_id,
                    )
                ]
        return receipts

    @api.depends('line_ids.product_id')
    def _compute_manual_product_ids(self):
        """Limiter la saisie manuelle aux articles de la réception."""
        for receipt in self:
            receipt.manual_product_ids = receipt.line_ids.product_id

    # ------------------------------------------------------------------
    # Saisie au scan
    # ------------------------------------------------------------------
    @api.onchange('barcode')
    def _onchange_barcode(self):
        """Augmenter la quantité de l'article scanné."""
        barcode = (self.barcode or '').strip()
        if not barcode:
            return None
        line = self.line_ids.filtered(
            lambda receipt_line: receipt_line.barcode == barcode,
        )[:1]
        if not line:
            self.barcode = False
            product = self.env['product.product'].search(
                [('barcode', '=', barcode)], limit=1,
            )
            message = _(
                "Aucun article de cette réception ne correspond au code-barres "
                "%(code)s.",
                code=barcode,
            )
            if product:
                message = _(
                    "L'article %(product)s ne fait pas partie de cette "
                    "commande : vérifiez le bon de réception.",
                    product=product.display_name,
                )
            return {
                'warning': {
                    'title': _("Article hors commande"),
                    'message': message,
                },
            }
        line.quantity += 1.0
        self.barcode = False
        return None

    def _hanout_reopen(self):
        """Rouvrir le même écran pour afficher les quantités enregistrées."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Réception"),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def _hanout_back_to_list(self):
        """Retourner à la liste des réceptions à traiter."""
        action = self.env['ir.actions.act_window']._for_xml_id(
            'hanout_gest.action_hanout_receipt_picking',
        )
        action['target'] = 'current'
        return action

    def action_receive_all(self):
        """Reprendre la quantité commandée sur toutes les lignes."""
        self.ensure_one()
        for line in self.line_ids:
            line.quantity = line.product_uom_qty
        return self._hanout_reopen()

    def action_add_manual_quantity(self):
        """Ajouter une quantité reçue sans scanner l'article.

        Utile quand l'étiquette est illisible ou que le code-barres n'est pas
        disponible : l'article est choisi dans la commande, la quantité est
        saisie au clavier, puis additionnée à la quantité déjà reçue.
        """
        self.ensure_one()
        product = self.manual_product_id
        if not product:
            raise UserError(_("Choisissez l'article à recevoir."))
        quantity = self.manual_quantity
        if quantity <= 0:
            raise UserError(_(
                "Saisissez une quantité reçue supérieure à zéro.",
            ))
        line = self.line_ids.filtered(
            lambda receipt_line: receipt_line.product_id == product,
        )[:1]
        if not line:
            raise UserError(_(
                "L'article %(product)s ne fait pas partie de cette "
                "réception.",
                product=product.display_name,
            ))
        new_quantity = line.quantity + quantity
        if float_compare(
            new_quantity,
            line.product_uom_qty,
            precision_rounding=line.uom_id.rounding,
        ) > 0:
            raise UserError(_(
                "La quantité reçue de %(product)s dépasserait la quantité "
                "commandée (%(ordered)s %(uom)s). Modifiez la commande "
                "fournisseur si le fournisseur en a livré davantage.",
                product=product.display_name,
                ordered=line.product_uom_qty,
                uom=line.uom_id.name,
            ))
        line.quantity = new_quantity
        self.manual_product_id = False
        self.manual_quantity = 1.0
        return self._hanout_reopen()

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------
    def _check_lines(self):
        """Contrôler la saisie avant de valider la réception."""
        self.ensure_one()
        picking = self.picking_id
        if picking.picking_type_code != 'incoming':
            raise UserError(_(
                "La réception guidée ne s'applique qu'aux bons de réception "
                "fournisseur.",
            ))
        if picking.state in ('done', 'cancel'):
            raise UserError(_("Ce bon de réception est déjà clôturé."))
        if not self.shop_id:
            raise UserError(_(
                "Cette réception n'est rattachée à aucun magasin hanout.",
            ))
        if not self.line_ids:
            raise UserError(_("Cette réception ne contient aucun article."))
        if not any(line.quantity > 0 for line in self.line_ids):
            raise UserError(_("Saisissez au moins une quantité reçue."))
        for line in self.line_ids:
            if line.quantity < 0:
                raise UserError(_(
                    "La quantité reçue de %(product)s ne peut pas être "
                    "négative.",
                    product=line.product_id.display_name,
                ))
            if float_compare(
                line.quantity,
                line.product_uom_qty,
                precision_rounding=line.uom_id.rounding,
            ) > 0:
                raise UserError(_(
                    "La quantité reçue de %(product)s dépasse la quantité "
                    "commandée (%(ordered)s %(uom)s). Modifiez la commande "
                    "fournisseur si le fournisseur en a livré davantage.",
                    product=line.product_id.display_name,
                    ordered=line.product_uom_qty,
                    uom=line.uom_id.name,
                ))
            if line.product_id.tracking != 'none':
                raise UserError(_(
                    "L'article %(product)s est suivi par lot ou numéro de "
                    "série : utilisez la réception standard d'Odoo pour "
                    "encoder les lots.",
                    product=line.product_id.display_name,
                ))
            if line.move_id.picking_id != picking:
                raise UserError(_(
                    "L'article %(product)s n'appartient pas à ce bon de "
                    "réception.",
                    product=line.product_id.display_name,
                ))

    def action_validate(self):
        """Enregistrer les quantités reçues et clôturer la réception."""
        self.ensure_one()
        self._check_lines()
        picking = self.picking_id
        for line in self.line_ids:
            line.move_id.write({
                'quantity': line.quantity,
                'picked': line.quantity > 0,
            })
        result = picking.with_context(skip_backorder=True).button_validate()
        if isinstance(result, dict):
            return result
        backorder = picking.backorder_ids[:1]
        if backorder:
            message = _(
                "Réception %(picking)s validée. Le reliquat %(backorder)s "
                "reste à recevoir.",
                picking=picking.name,
                backorder=backorder.name,
            )
        else:
            message = _(
                "Réception %(picking)s validée : la marchandise est rangée "
                "dans %(location)s.",
                picking=picking.name,
                location=picking.location_dest_id.display_name,
            )
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Réception enregistrée"),
                'message': message,
                'type': 'success',
                'next': self._hanout_back_to_list(),
            },
        }


class HanoutReceiptLine(models.TransientModel):
    """Ligne de réception : article attendu et quantité réellement reçue."""

    _name = 'hanout.receipt.line'
    _description = "Ligne de réception guidée"
    _order = 'id'

    receipt_id = fields.Many2one(
        comodel_name='hanout.receipt',
        string="Réception",
        required=True,
        ondelete='cascade',
    )
    move_id = fields.Many2one(
        comodel_name='stock.move',
        string="Mouvement de stock",
        required=True,
        readonly=True,
        ondelete='cascade',
    )
    product_id = fields.Many2one(
        related='move_id.product_id',
        string="Article",
        readonly=True,
    )
    barcode = fields.Char(
        related='product_id.barcode',
        string="Code-barres",
        readonly=True,
    )
    product_uom_qty = fields.Float(
        related='move_id.product_uom_qty',
        string="Commandé",
        readonly=True,
    )
    quantity = fields.Float(
        string="Reçu",
        digits='Product Unit of Measure',
    )
    uom_id = fields.Many2one(
        related='move_id.product_uom',
        string="Unité",
        readonly=True,
    )
