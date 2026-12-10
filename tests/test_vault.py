"""
Pruebas de la capa de acceso a la boveda (cfdi_app.vault, Task B3).

Cubren la enumeracion de carpetas (RFC/tipo/año/mes), la construccion de la
lista de carpetas para el pipeline y la REGLA DURA de un solo RFC por carga.
Solo tocan carpetas temporales; no dependen de la boveda real del usuario.
"""
import os
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from cfdi_app import vault  # noqa: E402


def _make_vault(root, tree):
    """tree = {rfc: {tipo: {year: [months]}}} -> crea las carpetas."""
    for rfc, tipos in tree.items():
        for tipo, years in tipos.items():
            for year, months in years.items():
                for month in months:
                    os.makedirs(os.path.join(root, rfc, tipo, year, month))


class _VaultTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()


class TestFolderVaultSourceEnumeration(_VaultTestCase):
    def test_empty_vault_has_no_rfcs(self):
        src = vault.FolderVaultSource(self.root)
        self.assertEqual(src.rfcs(), [])

    def test_missing_root_has_no_rfcs(self):
        src = vault.FolderVaultSource(os.path.join(self.root, "no_existe"))
        self.assertEqual(src.rfcs(), [])

    def test_lists_rfcs_sorted(self):
        _make_vault(self.root, {
            "BBB020202BBB": {"Emitidas": {"2025": ["01"]}},
            "AAA010101AAA": {"Emitidas": {"2025": ["01"]}},
        })
        src = vault.FolderVaultSource(self.root)
        self.assertEqual(src.rfcs(), ["AAA010101AAA", "BBB020202BBB"])

    def test_tipos_are_canonically_ordered(self):
        # En disco puede aparecer Recibidas antes que Emitidas; se normaliza.
        _make_vault(self.root, {
            "AAA010101AAA": {"Recibidas": {"2025": ["01"]}, "Emitidas": {"2025": ["01"]}},
        })
        src = vault.FolderVaultSource(self.root)
        self.assertEqual(src.tipos("AAA010101AAA"), ["Emitidas", "Recibidas"])

    def test_years_filters_non_year_dirs(self):
        _make_vault(self.root, {"AAA010101AAA": {"Emitidas": {"2025": ["01"], "2024": ["12"]}}})
        os.makedirs(os.path.join(self.root, "AAA010101AAA", "Emitidas", "basura"))
        src = vault.FolderVaultSource(self.root)
        self.assertEqual(src.years("AAA010101AAA", "Emitidas"), ["2024", "2025"])

    def test_months_filters_invalid_months(self):
        _make_vault(self.root, {"AAA010101AAA": {"Emitidas": {"2025": ["01", "12"]}}})
        os.makedirs(os.path.join(self.root, "AAA010101AAA", "Emitidas", "2025", "13"))
        os.makedirs(os.path.join(self.root, "AAA010101AAA", "Emitidas", "2025", "xx"))
        src = vault.FolderVaultSource(self.root)
        self.assertEqual(src.months("AAA010101AAA", "Emitidas", "2025"), ["01", "12"])

    def test_folders_for_resolves_each_level(self):
        _make_vault(self.root, {"AAA010101AAA": {"Emitidas": {"2025": ["01"]}}})
        src = vault.FolderVaultSource(self.root)
        month = src.folders_for("AAA010101AAA", "Emitidas", "2025", "01")
        year = src.folders_for("AAA010101AAA", "Emitidas", "2025")
        tipo = src.folders_for("AAA010101AAA", "Emitidas")
        self.assertEqual(month, [os.path.join(self.root, "AAA010101AAA", "Emitidas", "2025", "01")])
        self.assertEqual(year, [os.path.join(self.root, "AAA010101AAA", "Emitidas", "2025")])
        self.assertEqual(tipo, [os.path.join(self.root, "AAA010101AAA", "Emitidas")])

    def test_folders_for_missing_returns_empty(self):
        src = vault.FolderVaultSource(self.root)
        self.assertEqual(src.folders_for("NADA", "Emitidas", "2025", "01"), [])

    def test_rfcs_filters_non_rfc_folders(self):
        """D37: carpetas basura ("Here", "Master") no son RFCs validos."""
        _make_vault(self.root, {"AAA010101AAA": {"Emitidas": {"2025": ["01"]}}})
        os.makedirs(os.path.join(self.root, "Here"))
        os.makedirs(os.path.join(self.root, "Master"))
        src = vault.FolderVaultSource(self.root)
        self.assertEqual(src.rfcs(), ["AAA010101AAA"])

    def test_rfcs_accepts_persona_fisica_and_moral(self):
        _make_vault(self.root, {
            "AAA010101AAA": {"Emitidas": {"2025": ["01"]}},   # moral: 3+6+3
            "BBBB020202B22": {"Emitidas": {"2025": ["01"]}},  # fisica: 4+6+3
        })
        src = vault.FolderVaultSource(self.root)
        self.assertEqual(src.rfcs(), ["AAA010101AAA", "BBBB020202B22"])

    def test_rfcs_is_case_insensitive(self):
        _make_vault(self.root, {"aaa010101aaa": {"Emitidas": {"2025": ["01"]}}})
        src = vault.FolderVaultSource(self.root)
        self.assertEqual(src.rfcs(), ["aaa010101aaa"])


class TestSoloConDatos(_VaultTestCase):
    """La barra lateral solo muestra RFC, direccion, año y mes con comprobantes
    (.xml/.zip), como MiAdminXML; sin la bandera se lista todo lo del disco."""

    def _xml(self, *partes):
        carpeta = os.path.join(self.root, *partes)
        os.makedirs(carpeta, exist_ok=True)
        open(os.path.join(carpeta, "a.xml"), "w").close()

    def setUp(self):
        super().setUp()
        # Esqueleto vacio estilo plantilla: 2026-2030 con 12 meses, sin nada.
        for tipo in ("Emitidas", "Recibidas"):
            for year in ("2026", "2027", "2028"):
                for m in range(1, 13):
                    os.makedirs(os.path.join(
                        self.root, "AAA010101AAA", tipo, year, f"{m:02d}"))
        os.makedirs(os.path.join(self.root, "BBB010101BBB", "Emitidas", "2026", "01"))
        self._xml("AAA010101AAA", "Recibidas", "2026", "11")
        self.src = vault.FolderVaultSource(self.root)

    def test_sin_la_bandera_lista_todo_lo_que_hay_en_disco(self):
        self.assertEqual(self.src.rfcs(), ["AAA010101AAA", "BBB010101BBB"])
        self.assertEqual(self.src.tipos("AAA010101AAA"), ["Emitidas", "Recibidas"])
        self.assertEqual(self.src.years("AAA010101AAA", "Recibidas"),
                         ["2026", "2027", "2028"])
        self.assertEqual(len(self.src.months("AAA010101AAA", "Recibidas", "2026")), 12)

    def test_con_la_bandera_solo_lo_que_tiene_comprobantes(self):
        self.assertEqual(self.src.rfcs(solo_con_datos=True), ["AAA010101AAA"])
        self.assertEqual(self.src.tipos("AAA010101AAA", solo_con_datos=True),
                         ["Recibidas"])
        self.assertEqual(
            self.src.years("AAA010101AAA", "Recibidas", solo_con_datos=True),
            ["2026"])
        self.assertEqual(
            self.src.months("AAA010101AAA", "Recibidas", "2026", solo_con_datos=True),
            ["11"])

    def test_un_zip_o_un_xml_en_subcarpeta_cuentan(self):
        carpeta = os.path.join(self.root, "BBB010101BBB", "Emitidas", "2026", "01", "sub")
        os.makedirs(carpeta)
        open(os.path.join(carpeta, "lote.ZIP"), "w").close()
        self.assertEqual(self.src.rfcs(solo_con_datos=True),
                         ["AAA010101AAA", "BBB010101BBB"])
        self.assertEqual(
            self.src.months("BBB010101BBB", "Emitidas", "2026", solo_con_datos=True),
            ["01"])

    def test_otros_archivos_no_cuentan(self):
        carpeta = os.path.join(self.root, "BBB010101BBB", "Emitidas", "2026", "01")
        open(os.path.join(carpeta, "notas.txt"), "w").close()
        self.assertEqual(self.src.rfcs(solo_con_datos=True), ["AAA010101AAA"])

    def test_la_deteccion_de_boveda_no_depende_del_filtro(self):
        # Una boveda recien armada, solo esqueleto, se sigue reconociendo.
        vacia = os.path.join(self.root, "otra")
        os.makedirs(os.path.join(vacia, "CCC010101CCC", "Emitidas", "2026", "01"))
        # (ruta, se_ajusto): False = ya traia RFCs, se usa tal cual.
        self.assertEqual(vault.resolve_vault_candidate(vacia), (vacia, False))
        self.assertEqual(vault.FolderVaultSource(vacia).rfcs(), ["CCC010101CCC"])


class TestBuildLoadFolders(_VaultTestCase):
    def setUp(self):
        super().setUp()
        _make_vault(self.root, {
            "AAA010101AAA": {
                "Emitidas": {"2025": ["01", "02", "03"]},
                "Recibidas": {"2025": ["01", "02", "03"]},
            },
        })
        self.src = vault.FolderVaultSource(self.root)

    def test_builds_folder_list_for_selected_months(self):
        sels = [
            ("AAA010101AAA", "Emitidas", "2025", "01"),
            ("AAA010101AAA", "Emitidas", "2025", "02"),
        ]
        folders = vault.build_load_folders(self.src, sels)
        self.assertEqual(len(folders), 2)

    def test_deduplicates_overlapping_selections(self):
        # El año completo y un mes suelto del mismo año se solapan.
        sels = [
            ("AAA010101AAA", "Emitidas", "2025", None),   # todo el año
            ("AAA010101AAA", "Emitidas", "2025", "01"),   # y ademas enero
        ]
        folders = vault.build_load_folders(self.src, sels)
        # Rutas distintas (año vs mes) pero sin duplicar la MISMA ruta.
        self.assertEqual(len(folders), len(set(os.path.normcase(f) for f in folders)))

    def test_single_rfc_allows_multiple_periods(self):
        sels = [
            ("AAA010101AAA", "Emitidas", "2025", "01"),
            ("AAA010101AAA", "Emitidas", "2025", "03"),
        ]
        # No debe lanzar: comparar periodos del MISMO RFC esta permitido.
        folders = vault.build_load_folders(self.src, sels)
        self.assertEqual(len(folders), 2)

    def test_multiple_rfcs_raises(self):
        _make_vault(self.root, {"BBB020202BBB": {"Emitidas": {"2025": ["01"]}}})
        sels = [
            ("AAA010101AAA", "Emitidas", "2025", "01"),
            ("BBB020202BBB", "Emitidas", "2025", "01"),
        ]
        with self.assertRaises(vault.MultipleRfcError) as ctx:
            vault.build_load_folders(self.src, sels)
        self.assertEqual(ctx.exception.rfcs, ["AAA010101AAA", "BBB020202BBB"])

    def test_empty_selection_yields_empty_list(self):
        self.assertEqual(vault.build_load_folders(self.src, []), [])

    def test_same_tipo_different_years_is_allowed(self):
        # Comparar periodos del MISMO RFC y la MISMA direccion sigue permitido.
        _make_vault(self.root, {"AAA010101AAA": {"Emitidas": {"2024": ["12"]}}})
        sels = [
            ("AAA010101AAA", "Emitidas", "2025", "01"),
            ("AAA010101AAA", "Emitidas", "2024", "12"),
        ]
        folders = vault.build_load_folders(self.src, sels)
        self.assertEqual(len(folders), 2)

    def test_mixing_emitidas_then_recibidas_raises(self):
        # Bug real 2026-07-25: este orden (Emitidas primero) era el que el
        # dueño reprodujo con el nombre generico "MixedRFCs_Report".
        sels = [
            ("AAA010101AAA", "Emitidas", "2025", None),    # todo el año
            ("AAA010101AAA", "Recibidas", "2025", None),   # todo el año
        ]
        with self.assertRaises(vault.MultipleTiposError) as ctx:
            vault.build_load_folders(self.src, sels)
        self.assertEqual(ctx.exception.tipos, ["Emitidas", "Recibidas"])

    def test_mixing_recibidas_then_emitidas_also_raises(self):
        # El orden inverso reportado por el dueño ("mixes both... need to
        # restart the app") - misma causa, debe fallar igual en ambos sentidos.
        sels = [
            ("AAA010101AAA", "Recibidas", "2025", None),
            ("AAA010101AAA", "Emitidas", "2025", None),
        ]
        with self.assertRaises(vault.MultipleTiposError):
            vault.build_load_folders(self.src, sels)


class TestResolveVaultCandidate(_VaultTestCase):
    """D41 ampliado 2026-07-19: adivina el nivel correcto de carpeta cuando el
    usuario no sabe si elegir la carpeta con los RFCs o su carpeta padre."""

    def test_folder_with_rfcs_directly_is_used_as_is(self):
        _make_vault(self.root, {"AAA010101AAA": {"Emitidas": {"2025": ["01"]}}})
        resolved, adjusted = vault.resolve_vault_candidate(self.root)
        self.assertEqual(resolved, os.path.abspath(self.root))
        self.assertFalse(adjusted)

    def test_parent_of_bovedacfdi_descends_automatically(self):
        boveda = os.path.join(self.root, "BovedaCFDI")
        _make_vault(boveda, {"AAA010101AAA": {"Emitidas": {"2025": ["01"]}}})
        resolved, adjusted = vault.resolve_vault_candidate(self.root)
        self.assertEqual(resolved, os.path.abspath(boveda))
        self.assertTrue(adjusted)

    def test_bovedacfdi_detection_is_case_insensitive(self):
        boveda = os.path.join(self.root, "bovedaCFDI")
        _make_vault(boveda, {"AAA010101AAA": {"Emitidas": {"2025": ["01"]}}})
        resolved, adjusted = vault.resolve_vault_candidate(self.root)
        self.assertEqual(resolved, os.path.abspath(boveda))
        self.assertTrue(adjusted)

    def test_rfc_folder_chosen_by_mistake_steps_up_to_parent(self):
        _make_vault(self.root, {"AAA010101AAA": {"Emitidas": {"2025": ["01"]}}})
        rfc_folder = os.path.join(self.root, "AAA010101AAA")
        resolved, adjusted = vault.resolve_vault_candidate(rfc_folder)
        self.assertEqual(resolved, os.path.abspath(self.root))
        self.assertTrue(adjusted)

    def test_folder_with_nothing_matching_is_returned_unchanged(self):
        empty = os.path.join(self.root, "vacia")
        os.makedirs(empty)
        resolved, adjusted = vault.resolve_vault_candidate(empty)
        self.assertEqual(resolved, os.path.abspath(empty))
        self.assertFalse(adjusted)

    def test_missing_folder_does_not_raise(self):
        missing = os.path.join(self.root, "no_existe")
        resolved, adjusted = vault.resolve_vault_candidate(missing)
        self.assertEqual(resolved, os.path.abspath(missing))
        self.assertFalse(adjusted)


if __name__ == "__main__":
    unittest.main(verbosity=2)
