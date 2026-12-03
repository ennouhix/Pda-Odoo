# -*- coding: utf-8 -*-
"""Catalogue de démonstration d'un hanout réel.

Le fichier de données XML crée les huit articles historiques, sans stock ni
seuil. Ce module complète la base de démonstration avec un catalogue de
quartier crédible : catégories de caisse, une soixantaine d'articles avec
code-barres et prix en dirhams, stock réel dans la boutique et dans la
réserve de l'entrepôt, seuils de réapprovisionnement et clients du carnet.

Le chargement est idempotent : chaque enregistrement est retrouvé par son
identifiant externe (ou son code article), puis créé seulement s'il manque.
Le stock est ramené à la quantité cible pour que la démonstration reste
cohérente après une réinstallation.
"""
import logging

_logger = logging.getLogger(__name__)

# Seuil de réapprovisionnement commun aux articles de démonstration : un
# article à 6 unités ou moins affiche « Stock faible » en caisse.
REORDER_MIN_QTY = 6
REORDER_MAX_QTY = 30

# (nom de la catégorie POS, identifiant externe)
POS_CATEGORIES = (
    ("Boissons", "pos_categ_boissons"),
    ("Épicerie", "pos_categ_epicerie"),
    ("Produits frais", "pos_categ_produits_frais"),
    ("Hygiène", "pos_categ_hygiene"),
    ("Entretien", "pos_categ_entretien"),
    ("Snacks", "pos_categ_snacks"),
    ("Bazar", "pos_categ_bazar"),
)

# (code, nom, catégorie POS, prix, stock boutique, stock entrepôt)
CATALOG = (
    # Boissons
    ("EAU-6L", "Eau minérale 6 L", "Boissons", 6.00, 24, 48),
    ("EAU-05", "Eau minérale 0,5 L", "Boissons", 3.00, 40, 60),
    ("COCA-15", "Coca-Cola 1,5 L", "Boissons", 12.00, 18, 36),
    ("FANTA-15", "Fanta orange 1,5 L", "Boissons", 11.00, 12, 24),
    ("HAWAI-15", "Hawai tropical 1,5 L", "Boissons", 10.00, 10, 24),
    ("JUS-MAR", "Jus Marrakech orange 1 L", "Boissons", 8.00, 8, 24),
    ("REDBULL-25", "Red Bull 25 cl", "Boissons", 15.00, 8, 24),
    ("SIDI-ALI-33", "Sidi Ali 33 cl", "Boissons", 3.00, 30, 48),
    # Épicerie
    ("HUILE-5", "Huile de table 5 L", "Épicerie", 85.00, 8, 12),
    ("HUILE-1", "Huile de table 1 L", "Épicerie", 18.00, 14, 24),
    ("FARINE-1", "Farine de blé 1 kg", "Épicerie", 5.50, 20, 40),
    ("SEMOULE-1", "Semoule fine 1 kg", "Épicerie", 6.00, 18, 36),
    ("RIZ-1", "Riz 1 kg", "Épicerie", 12.00, 10, 24),
    ("PATES-500", "Spaghetti 500 g", "Épicerie", 7.50, 24, 48),
    ("TOMATE-400", "Concentré de tomate 400 g", "Épicerie", 8.50, 16, 32),
    ("THON-200", "Thon à l'huile 200 g", "Épicerie", 14.00, 12, 24),
    ("SARDINE-125", "Sardines à l'huile 125 g", "Épicerie", 6.50, 20, 40),
    ("OLIVES-200", "Olives vertes 200 g", "Épicerie", 9.00, 9, 18),
    ("VINAIGRE-1", "Vinaigre blanc 1 L", "Épicerie", 7.00, 7, 14),
    ("SEL-1", "Sel fin 1 kg", "Épicerie", 3.50, 15, 30),
    ("BISCUIT-200", "Biscuits sablés 200 g", "Épicerie", 5.00, 22, 44),
    ("CAFE-INST", "Café instantané 100 g", "Épicerie", 28.00, 8, 16),
    # Produits frais
    ("LAIT-05", "Lait demi-écrémé 0,5 L", "Produits frais", 4.00, 12, 24),
    ("YAOURT-4", "Yaourts nature x4", "Produits frais", 7.50, 10, 20),
    ("BEURRE-250", "Beurre doux 250 g", "Produits frais", 18.00, 6, 12),
    ("FROMAGE-200", "Fromage portions 200 g", "Produits frais", 15.00, 8, 16),
    ("PAIN-BLANC", "Pain blanc 500 g", "Produits frais", 1.50, 10, 20),
    ("MSEMEN-4", "Msemen x4", "Produits frais", 6.00, 8, 16),
    ("HARCHA-4", "Harcha x4", "Produits frais", 5.00, 6, 12),
    # Hygiène
    ("DENTIFRICE", "Dentifrice 75 ml", "Hygiène", 12.00, 8, 16),
    ("BROSSE", "Brosse à dents", "Hygiène", 8.00, 10, 20),
    ("SHAMPOING", "Shampoing 400 ml", "Hygiène", 25.00, 6, 12),
    ("PAPIER-4", "Papier toilette x4", "Hygiène", 15.00, 0, 12),
    ("COUCHES-20", "Couches bébé x20", "Hygiène", 45.00, 4, 8),
    ("MOUCHOIRS", "Mouchoirs x10", "Hygiène", 6.00, 14, 28),
    ("DEODORANT", "Déodorant", "Hygiène", 18.00, 5, 10),
    # Entretien
    ("JAVEL-1", "Javel 1 L", "Entretien", 6.00, 12, 24),
    ("VAISSELLE-500", "Liquide vaisselle 500 ml", "Entretien", 10.00, 9, 18),
    ("LESSIVE-3", "Lessive 3 kg", "Entretien", 35.00, 7, 14),
    ("EPONGE-3", "Éponges x3", "Entretien", 5.00, 16, 32),
    ("SAC-30", "Sacs poubelle x30", "Entretien", 12.00, 8, 16),
    ("NETTOYANT", "Nettoyant sol 1 L", "Entretien", 14.00, 6, 12),
    # Snacks
    ("CHIPS-90", "Chips 90 g", "Snacks", 5.00, 3, 24),
    ("CHOCO-100", "Chocolat au lait 100 g", "Snacks", 8.00, 12, 24),
    ("BONBON-100", "Bonbons 100 g", "Snacks", 4.00, 18, 36),
    ("CHEWING", "Chewing-gum", "Snacks", 3.00, 25, 50),
    ("CACAHUETE-200", "Cacahuètes grillées 200 g", "Snacks", 7.00, 10, 20),
    ("GATEAU-6", "Gâteaux fourrés x6", "Snacks", 9.00, 9, 18),
    # Bazar
    ("PILE-AA", "Piles AA x2", "Bazar", 10.00, 0, 20),
    ("BRIQUET", "Briquet", "Bazar", 3.00, 20, 40),
    ("ALLUMETTE", "Allumettes", "Bazar", 1.50, 30, 60),
    ("AMPOULE", "Ampoule LED 9 W", "Bazar", 20.00, 2, 10),
    ("BOUGIE", "Bougie", "Bazar", 4.00, 8, 16),
)

# Articles du fichier XML historique : quantités de départ en boutique et en
# réserve, pour que toute la démonstration parte d'un stock cohérent.
EXISTING_STOCK = {
    "EAU-15": (30, 40),
    "PAIN-500": (12, 40),
    "LAIT-1": (14, 40),
    "THE-200": (10, 30),
    "SUCRE-1": (16, 30),
    "CAFE-250": (8, 30),
    "OEUF-6": (12, 30),
    "SAVON-1": (10, 30),
}

# (identifiant externe, nom, téléphone, plafond carnet)
CUSTOMERS = (
    ("partner_fatima", "Fatima — épicerie du coin", "06 61 10 20 30", 500.00),
    ("partner_hassan", "Hassan — voisin", "06 62 40 50 60", 200.00),
    ("partner_aicha", "Aïcha — famille", "06 63 70 80 90", 300.00),
)


def _register(env, xmlid, record):
    """Rattacher un enregistrement au module pour la désinstallation."""
    env["ir.model.data"].create({
        "module": "hanout_demo",
        "name": xmlid,
        "model": record._name,
        "res_id": record.id,
        "noupdate": True,
    })


def _pos_category(env, name, xmlid):
    """Retourner la catégorie POS, la créer si elle manque."""
    category = env.ref("hanout_demo.%s" % xmlid, raise_if_not_found=False)
    if category:
        return category
    category = env["pos.category"].create({"name": name})
    _register(env, xmlid, category)
    return category


def _barcode(index):
    """Code-barres EAN-13 fictif mais unique, préfixe marocain 611."""
    return "6110001%06d" % (100 + index)


def _product(env, code, name, barcode, price, category):
    """Retourner l'article (par code), le créer si nécessaire."""
    template = env["product.template"].search(
        [("default_code", "=", code)], limit=1,
    )
    if template:
        return template
    template = env["product.template"].create({
        "name": name,
        "default_code": code,
        "barcode": barcode,
        "list_price": price,
        "is_storable": True,
        "available_in_pos": True,
        "pos_categ_ids": [(6, 0, [category.id])],
        "taxes_id": [(5, 0, 0)],
        "supplier_taxes_id": [(5, 0, 0)],
    })
    _register(env, "seed_product_%s" % code.lower().replace("-", "_"), template)
    return template


def _set_stock(env, product, location, target):
    """Aligner le stock d'un article sur la quantité cible."""
    quant_model = env["stock.quant"]
    variant = product.product_variant_id
    current = quant_model._get_available_quantity(variant, location)
    delta = float(target) - current
    if delta:
        quant_model._update_available_quantity(variant, location, delta)


def _ensure_orderpoint(env, product, location):
    """Créer le seuil de réapprovisionnement de l'article s'il manque."""
    orderpoint = env["stock.warehouse.orderpoint"].search(
        [("product_id", "=", product.product_variant_id.id)], limit=1,
    )
    if orderpoint:
        return
    env["stock.warehouse.orderpoint"].create({
        "product_id": product.product_variant_id.id,
        "location_id": location.id,
        "product_min_qty": REORDER_MIN_QTY,
        "product_max_qty": REORDER_MAX_QTY,
        "trigger": "auto",
    })


def _customers(env):
    """Clients du carnet de crédit, avec des plafonds différents."""
    for xmlid, name, phone, limit in CUSTOMERS:
        partner = env.ref("hanout_demo.%s" % xmlid, raise_if_not_found=False)
        if partner:
            continue
        partner = env["res.partner"].create({
            "name": name,
            "phone": phone,
            "customer_rank": 1,
            "hanout_credit_limit": limit,
        })
        _register(env, xmlid, partner)


def seed_hanout_catalog(env):
    """Charger le catalogue de démonstration d'un hanout de quartier."""
    shop_location = env.ref(
        "hanout_demo.stock_location_hanout_casa", raise_if_not_found=False,
    )
    warehouse_location = env.ref(
        "stock.stock_location_stock", raise_if_not_found=False,
    )
    if not shop_location or not warehouse_location:
        _logger.warning(
            "Hanout demo : magasin ou entrepôt de démonstration introuvable, "
            "catalogue non chargé.",
        )
        return

    categories = {
        name: _pos_category(env, name, xmlid)
        for name, xmlid in POS_CATEGORIES
    }

    for index, (code, name, category_name, price, shop_qty, stock_qty) in enumerate(
        CATALOG, start=1
    ):
        product = _product(
            env, code, name, _barcode(index), price, categories[category_name],
        )
        _set_stock(env, product, shop_location, shop_qty)
        _set_stock(env, product, warehouse_location, stock_qty)
        _ensure_orderpoint(env, product, warehouse_location)

    # Articles historiques : même cohérence de stock et de seuil.
    for code, (shop_qty, stock_qty) in EXISTING_STOCK.items():
        product = env["product.template"].search(
            [("default_code", "=", code)], limit=1,
        )
        if not product:
            continue
        _set_stock(env, product, shop_location, shop_qty)
        _set_stock(env, product, warehouse_location, stock_qty)
        _ensure_orderpoint(env, product, warehouse_location)

    _customers(env)
    _logger.info(
        "Hanout demo : catalogue de %s articles chargé (stock, seuils et "
        "clients carnet).", len(CATALOG) + len(EXISTING_STOCK),
    )


def post_init(env):
    """Charger le catalogue dès l'installation du module de démonstration."""
    seed_hanout_catalog(env)
