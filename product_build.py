"""Select the installable CLI closure explicitly, including in source distributions."""
from pathlib import Path

from setuptools.command.build_py import build_py


# Names are relative to each package. Keep research scripts in the checkout.
MODULES = {
    "vg.analysis": """
        final_screen_checks win_loss_detector
        boundary_evidence boundary_pools column_evidence column_ledger combat_evidence
        combat_pools combat_projectiles combat_subject combat_timing delayed_sources
        elapsed_inputs encounter_windows endpoint_fields event_contacts event_endpoints
        event_evidence event_relay event_returns event_sides impact_accounting
        launch_evidence native_event_fields observation_windows progression_evidence
        record_fields record_links record_progression scale_evidence scale_signals
        score_amounts score_checks score_context score_evidence score_routes
        score_signals snapshot_vectors spawn_comparisons spawn_section spawn_tags
        status_auxiliary status_evidence status_forecasts status_outcomes
        status_projections status_spans status_transitions status_windows
        structure_trace synchronous_xp
    """,
    "vg.core": """
        analysis_eligibility batch_result cff_resource cli_encoding definition_catalog
        display_values entity_definition hero_matcher kda_detector legacy_inputs native_gold
        native_inventory native_query native_roster native_stats recorded_mode
        recording_identity replay_input replay_output report_recovery report_transaction
        stat_evidence stored_paths truth_input unified_decoder vgr_catalog vgr_mapping vgr_parser
        vgr_records vgr_truth
        packed_sections
    """,
    "vg.decoder_v2": """
        __init__ batch_decode compare_matches comparison_export comparison_inputs
        comparison_stats comparison_view completeness credit_events decode_match duration
        evidence_events evidence_export export_roster gold index_export kda manifest
        match_flow match_timeline minion_policy minions models player_blocks player_events
        player_growth player_state registry report_inputs review_evidence screen_evidence
        timeline_checks timeline_view winner
        match_history history_contract history_data
        history_catalog history_db history_export history_ingest history_sources history_storage
        hero_stats hero_store hero_view hero_windows
        elapsed_witness encounter_index hud_clock hud_support impact_totals
        inspect_records record_inspection record_ledger record_state record_view
        spawn_links
    """,
    "vg.decoder_v2.record_playback": """
        __init__ __main__ compact_refs indexed_state references report viewer windows
    """,
    "vg.scoreboard": """
        __init__ __main__ server summary upload worker
    """,
}


class ProductBuild(build_py):
    def finalize_options(self):
        super().finalize_options()
        # Ship the viewer only when the distribution exposes its command.
        scripts = self.distribution.entry_points.get("console_scripts", ())
        if not any(entry.partition("=")[0].strip() == "vgr-web" for entry in scripts):
            self.packages = [name for name in self.packages if name != "vg.scoreboard"]

    @staticmethod
    def _source(directory, name):
        path = Path(directory) / name
        # The build root may use a Windows short name. Normalize only that
        # prefix before checking for redirects inside the source tree.
        source = Path.cwd().resolve() / path
        if path.anchor or ".." in path.parts or not source.is_file() or source.resolve() != source:
            raise RuntimeError(f"Missing or linked release input: {path}")
        return str(path)

    def find_package_modules(self, package, package_dir):
        return [(package, name, self._source(package_dir, name + ".py"))
                for name in MODULES[package].split()]

    def find_data_files(self, package, src_dir):
        # Literal assets only. A missing required file must fail the build.
        return [self._source(src_dir, name) for name in self.package_data.get(package, ())]

    def run(self):
        # A previous broader build must never leak into a narrower wheel.
        dest = Path(self.build_lib)
        expected = {Path(p) for p in self.get_outputs(include_bytecode=False)}
        if dest.is_symlink():
            raise RuntimeError("Linked build directory. Use a fresh build directory.")
        for path in dest.rglob("*"):
            if path.is_symlink() or (path.is_file() and path not in expected):
                raise RuntimeError("Unexpected files in build output. Use a fresh build directory.")
        self.force = True
        super().run()
