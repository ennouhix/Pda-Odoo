# -*- coding: utf-8 -*-
"""Nettoyage du rapport Z-Report créé avec un xmlid en conflit.

La version 19.0.1.10.0 définissait ``hanout_gest.report_hanout_z_report``
à la fois comme action de rapport et comme template QWeb. Les bases sur
lesquelles l'installation a échoué ont conservé l'action orpheline : on la
supprime avant que le template ne réutilise son xmlid.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    cr.execute(
        """
        SELECT d.id, d.res_id
        FROM ir_model_data d
        WHERE d.module = 'hanout_gest'
          AND d.name = 'report_hanout_z_report'
          AND d.model = 'ir.actions.report'
        """
    )
    for data_id, res_id in cr.fetchall():
        _logger.info(
            "Suppression de l'action Z-Report obsolète (res_id=%s)", res_id,
        )
        cr.execute("DELETE FROM ir_actions_report WHERE id = %s", (res_id,))
        cr.execute("DELETE FROM ir_model_data WHERE id = %s", (data_id,))
