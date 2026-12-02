# R1 refusal coverage in the Rust job

The 106 spellings follow the declaration order of `Reason::ALL` in
`host/crates/job/src/refusals.rs`. This inventory includes the job's Rust tests
through the builder and history fixtures from `b51a17406`. The table records the assertion in source. Execution on a
candidate or on the previous host must be recorded separately.

**JSON** means the test contains a fixed compact serialized reply or ordered
history row for this spelling. Some envelopes have dynamic fields (for example
the available skills or the history copied into a terminal result); the test
uses fixture data for them. **Field** means a test exercises the behavior or
inspects a particular field, without fixing the serialized envelope.
`rg -n 'fn <test name>' host/crates/job/src` locates each case. The generic
registry and constructor tests are excluded from these counts.

| Stable reason | Surface | Assertion | Representative Rust test |
|---|---|---|---|
| `binary_file` | Tool | JSON | `r1_file_helper_attachment_refusals_keep_path_before_reason` |
| `invalid_page` | Tool | JSON | `r1_file_helper_attachment_refusals_keep_path_before_reason` |
| `document_unreadable` | Tool | JSON | `r1_boundaries_image_document_and_media_readers_propagate_different_errors` |
| `file_missing` | Tool | JSON | `r1_file_helper_source_refusals_leave_the_next_edit_available` |
| `edit_file_missing` | Tool | JSON | `r1_file_helper_source_refusals_leave_the_next_edit_available` |
| `no_change` | Tool | JSON | `r1_file_helper_source_refusals_leave_the_next_edit_available` |
| `placeholder_content` | Tool | JSON | `r1_boundaries_placeholder_and_host_support_keep_the_real_files` |
| `not_a_notebook` | Tool | JSON | `r1_file_helper_notebook_refusals_preserve_the_cells_until_correction` |
| `edit_required` | Tool | JSON | `an_edit_required_refusal_says_when_a_rewrite_is_taken` |
| `second_implementation` | Tool | JSON | `a_call_the_host_asked_to_send_again_is_not_a_repeated_call` |
| `file_of_the_shown_run` | Tool + history/facts/stop | JSON | `the_file_of_the_shown_run_is_kept_until_asked_twice` |
| `read_only_host_support` | Tool | JSON | `r1_boundaries_placeholder_and_host_support_keep_the_real_files` |
| `run_only` | Tool + history/facts/stop | JSON | `a_run_only_reading_is_a_hint_the_model_can_overrule` |
| `repeated_call` | Tool | JSON | `an_edit_already_applied_is_said_to_be_done` |
| `background_running` | Tool | JSON | `occupied_background_slot_can_be_released` |
| `invalid_on` | Tool | JSON | `run_guards_allow_the_corrected_check` |
| `unsupported_profile` | Tool | JSON | `run_guards_allow_the_corrected_check` |
| `previous_only_for_tests_and_commands` | Tool | JSON | `run_guards_allow_the_corrected_check` |
| `unknown_tool` | Tool | JSON | `a_job_without_the_web_is_not_offered_it` |
| `not_executed` | Tool | JSON | `r1_file_helper_builder_scope_is_checked_before_writing` |
| `invalid_seconds` | Tool | JSON | `observe_prerequisites_and_duration` |
| `invalid_command` | Tool | JSON | `command_arguments_and_background_availability` |
| `invalid_command_input` | Tool | JSON | `command_arguments_and_background_availability` |
| `unknown_command_id` | Tool | JSON | `occupied_background_slot_can_be_released` |
| `invalid_how` | Tool | JSON | `variant_inputs_and_original_output_can_be_corrected` |
| `input_not_in_command` | Tool | JSON | `variant_inputs_and_original_output_can_be_corrected` |
| `unreadable_input` | Tool | JSON | `variant_io_refusals_recover_after_the_workspace_is_available` |
| `not_an_image` | Tool | JSON | `view_image_asks_the_local_vision_model_about_an_image_under_build` |
| `image_outside_build` | Tool | JSON | `view_image_asks_the_local_vision_model_about_an_image_under_build` |
| `image_too_large` | Tool | JSON | `r1_boundaries_the_image_size_limit_runs_before_the_vision_gate` |
| `vision_unavailable` | Tool | JSON | `r1_boundaries_the_image_size_limit_runs_before_the_vision_gate` |
| `media_unreadable` | Tool | JSON | `r1_boundaries_image_document_and_media_readers_propagate_different_errors` |
| `not_a_table` | Tool | JSON | `query_table_gives_a_card_and_exact_totals_of_an_attached_table` |
| `too_many_questions` | Tool | JSON | `ask_person_waits_for_a_choice_and_leaves_it_to_arc_otherwise` |
| `invalid_question` | Tool | JSON | `ask_person_waits_for_a_choice_and_leaves_it_to_arc_otherwise` |
| `options_not_strings` | Tool | JSON | `ask_person_waits_for_a_choice_and_leaves_it_to_arc_otherwise` |
| `two_or_three_options` | Tool | JSON | `ask_person_waits_for_a_choice_and_leaves_it_to_arc_otherwise` |
| `option_too_long` | Tool | JSON | `ask_person_waits_for_a_choice_and_leaves_it_to_arc_otherwise` |
| `arguments_not_an_object` | Tool | JSON | `connector_write_waits_for_the_persons_yes_and_reports_a_no` |
| `too_many_writes` | Tool | JSON | `connector_write_waits_for_the_persons_yes_and_reports_a_no` |
| `write_denied` | Tool | JSON | `connector_write_waits_for_the_persons_yes_and_reports_a_no` |
| `write_not_allowed` | Tool | JSON | `a_read_only_connector_returns_the_original_write_refusal` |
| `source_preservation_required` | Tool + history/facts/stop | JSON | `a_read_only_request_on_the_tool_loop_keeps_every_source` |
| `not_a_source` | Tool | JSON | `read_file_of_a_file_listed_apart_says_it_exists_and_how_to_read_it` |
| `invalid_plan` | Tool | JSON | `r1_file_helper_plan_refusals_preserve_the_last_accepted_plan` |
| `unknown_skill` | Tool | JSON | `r1_file_helper_unknown_skill_exposes_the_available_names_for_recovery` |
| `person_wrote` | Tool | JSON | `r1_finish_web_two_pending_messages_defer_finish_and_the_third_stays_pending` |
| `web_after_connector` | Tool | JSON | `r1_finish_web_search_preserves_service_status_and_connector_history` |
| `no_previous_source` | Tool | JSON | `r1_finish_web_previous_snapshot_logs_restore_error_and_propagates_it` |
| `restore_failed` | History / facts | JSON | `r1_finish_web_previous_snapshot_logs_restore_error_and_propagates_it` |
| `not_a_web_page` | Tool | JSON | `a_web_job_can_open_its_page_and_other_jobs_never_see_the_tool` |
| `observation_unavailable` | Tool | JSON | `observe_prerequisites_and_duration` |
| `not_a_window_app` | Tool | JSON | `observe_prerequisites_and_duration` |
| `pip_install_elsewhere` | Tool | JSON | `pip_install_guard_reflects_the_terminal_level` |
| `use_install_package` | Tool | JSON | `pip_install_guard_reflects_the_terminal_level` |
| `variants_not_written` | Tool | JSON | `variant_io_refusals_recover_after_the_workspace_is_available` |
| `source_creation_required` | Tool + history/facts/stop | JSON | `r1_finish_web_two_pending_messages_defer_finish_and_the_third_stays_pending` |
| `media_file_required` | Tool | JSON | `a_change_that_leaves_a_delivered_picture_byte_identical_is_told_so` |
| `media_unchanged` | Tool | JSON | `a_change_that_leaves_a_delivered_picture_byte_identical_is_told_so` |
| `host_prerequisite` | Job stop | JSON | `r1_finish_web_host_prerequisite_returns_the_reason_and_final_history` |
| `migration_not_verified` | Job stop | Field | `a_migration_on_the_tool_loop_is_staged_at_finish_and_promoted_on_the_same_sources` |
| `needs_clarification` | Job stop | Field | `r1_boundaries_clarification_and_empty_turn_limit_are_job_results` |
| `turn_timeout` | History / facts | JSON | `timed_out_turn_resumes_and_delivers_the_unchanged_source_facts` |
| `thinking_budget` | History / facts | Field | `thinking_budget_keeps_the_measured_duration_and_recovers_on_the_next_turn` |
| `cut_off` | Tool | JSON | `a_cut_turn_runs_its_complete_calls_and_names_the_cause` |
| `no_image_text` | Tool | JSON | `r1_boundaries_image_document_and_media_readers_propagate_different_errors` |
| `image_unreadable` | Tool | JSON | `r1_boundaries_image_document_and_media_readers_propagate_different_errors` |
| `ambiguous_static_file` | Tool | JSON | `a_named_static_page_wins_over_index_and_an_ambiguous_single_delivery_is_refused` |
| `background_unavailable` | Tool | JSON | `command_arguments_and_background_availability` |
| `offline` | Tool | JSON | `r1_finish_web_search_preserves_service_status_and_connector_history` |
| `search_failed` | Tool | JSON | `r1_finish_web_search_preserves_service_status_and_connector_history` |
| `original_input_failed` | Tool | JSON | `variant_inputs_and_original_output_can_be_corrected` |
| `no_output` | Tool | JSON | `variant_inputs_and_original_output_can_be_corrected` |
| `no_changes` | History / facts | JSON | `timed_out_turn_resumes_and_delivers_the_unchanged_source_facts` |
| `delegate_disabled` | Tool | JSON | `r1_file_helper_delegate_validates_before_spending_the_six_calls` |
| `unknown_kind` | Tool | JSON | `r1_file_helper_delegate_validates_before_spending_the_six_calls` |
| `empty_task` | Tool | JSON | `r1_file_helper_delegate_validates_before_spending_the_six_calls` |
| `task_too_long` | Tool | JSON | `r1_file_helper_delegate_validates_before_spending_the_six_calls` |
| `delegation_limit` | Tool | JSON | `r1_file_helper_delegate_validates_before_spending_the_six_calls` |
| `subagent_no_report` | Tool | JSON | `r1_boundaries_a_helper_asked_for_a_report_stops_without_one` |
| `not_allowed_for_subagent` | Tool | JSON | `a_helpers_refusal_lists_the_tools_it_is_offered` |
| `background_not_for_subagent` | Tool | JSON | `r1_boundaries_a_helper_without_a_project_root_leaves_the_job_available` |
| `subagent_empty_report` | Tool | JSON | `test_a_report_given_as_text_or_json_is_bounded` |
| `part_files_required` | Tool | JSON | `refused_parts_keep_their_replies_and_accept_a_corrected_assignment` |
| `part_too_large` | Tool | JSON | `refused_parts_keep_their_replies_and_accept_a_corrected_assignment` |
| `part_path_not_allowed` | Tool | JSON | `refused_parts_keep_their_replies_and_accept_a_corrected_assignment` |
| `part_check_required` | Tool | JSON | `refused_parts_keep_their_replies_and_accept_a_corrected_assignment` |
| `outside_part` | Tool | JSON | `r1_file_helper_builder_scope_is_checked_before_writing` |
| `part_check_failed` | Tool | JSON | `failed_check_returns_the_replaced_file_and_retry_merges_the_fix` |
| `builder_unavailable` | Tool | JSON | `r1_boundaries_a_helper_without_a_project_root_leaves_the_job_available` |
| `merge_conflict` | Tool | JSON | `merge_conflict_returns_both_versions_and_retry_preserves_other_files` |
| `subagent_failed` | Fallback | Fallback | See fallback analysis below. |
| `stopped_by_person` | Tool | JSON | `a_subagent_stopped_from_the_panel_ends_at_once_and_arc_goes_on` |
| `invalid_cell` | Tool | JSON | `r1_file_helper_notebook_refusals_preserve_the_cells_until_correction` |
| `invalid_cell_type` | Tool | JSON | `r1_file_helper_notebook_refusals_preserve_the_cells_until_correction` |
| `cell_out_of_range` | Tool | JSON | `r1_file_helper_notebook_refusals_preserve_the_cells_until_correction` |
| `source_required` | Tool | JSON | `r1_file_helper_notebook_refusals_preserve_the_cells_until_correction` |
| `invalid_mode` | Tool | JSON | `r1_file_helper_notebook_refusals_preserve_the_cells_until_correction` |
| `invalid_arguments` | Tool | JSON | `r1_boundaries_argument_diagnostics_name_the_next_valid_call` |
| `arguments_mismatch` | Tool | JSON | `r1_boundaries_argument_diagnostics_name_the_next_valid_call` |
| `arguments_must_be_strings` | Tool | JSON | `r1_boundaries_argument_diagnostics_name_the_next_valid_call` |
| `command_denied` | Tool + history/facts/stop | JSON | `ask_runs_a_command_open_only_after_the_persons_yes` |
| `rewrite_refused_early` | History / facts | JSON | `rewrite_refused_early_records_the_two_history_rows_before_a_successful_edit` |
| `correction_limit` | Job stop | Field | `r1_finish_web_two_pending_messages_defer_finish_and_the_third_stays_pending` |
| `no_tool_calls` | Job stop | Field | `replies_without_tool_calls_deliver_the_files_with_the_facts` |
| `turn_limit` | Job stop | Field | `r1_boundaries_clarification_and_empty_turn_limit_are_job_results` |

Of the 106 rows, 99 have an ordered JSON example, six have a behavior or field example, and one is a defensive fallback.

## Recovery and limits by family

| Family | What a caller can do and where the limit is tested |
|---|---|
| Person and connectors | Invalid questions and options are corrected before spending the quota. After three accepted questions, on the next call the job asks the model to decide. Connector tests exhaust the actual write quota, simulate approval and refusal, and keep read-only services usable. After a connector read the job declines web calls; another connector read succeeds. |
| Files, notebook, plans and skills | A missing source lists the paths; a corrected call reads or edits it. Identical and placeholder writes leave the bytes untouched. Host support cannot be deleted. Tests retry with a valid notebook cell, plan step or advertised skill, exercise the 30-step plan limit and verify that bad updates add no plan history. Long rewrites, reimplementations and deletes have separate per-file repetition tests. |
| Attachments, image and table readers | The helper subprocess returns blank OCR, failed OCR, valid OCR and a failed recording probe. A real damaged PDF fails and a readable PDF succeeds. The exact image limit passes the size gate and one more byte is refused. No speech or vision model is necessary for these tests. Table SQL errors and document-page errors supplied by the underlying reader retain that reader's fields. |
| Commands, probes and variants | The tests run a corrected check; release a background slot; switch terminal levels for package installation; and recover after an injected input read or output write fails. The window/tool matrix is checked using a fake workspace. A sandbox refusal can carry its own reason. |
| Delegation and builder parts | The tests separate validation from the six-call budget, count Unicode characters at 2,000 and 2,001, and accept 20 part paths. A request outside the part and an over-quota call leave the project untouched. An in-scope write succeeds. A builder has to have a project root; another helper can still read. Partial results, merging conflicts, reports and a person stopping a helper have dedicated tests. |
| Finish, rework and stop | At most two pending-person deferrals are returned while a turn is left. The third empty-source finish stops the job; corrected sources can be delivered. A media request names the missing file, then names the byte-identical old file only once. A read-only edit names the changed paths before stopping an unrepaired job. A missing host prerequisite stops immediately with the original detail and history. Clarification and turn exhaustion are terminal results; a clarified job continues. |
| History and dynamic causes | A failed restore records `restore_failed` but propagates the actual workspace error. Timeouts, thinking budgets and early stream rejection write history; a no-change receipt records facts. The page service supplies its own status, and a provider may contribute the error text. Closed enumeration of those dynamic strings would change the API. |

**Defensive fallback.** The current builder inspects the failed outcome of
`Subagent::work` in `developer_builder.rs`. All ordinary failed outcomes
from that method and its report normalizer already supply a reason. The
`subagent_failed` substitution would require a malformed internal report
without a reason. Fabricating such a producer would exercise a path the current
job cannot enter through its public workflow.

The JSON examples cover the named branch in the representative test, not all
possible filesystem errors or every localization. Some reasons have different
envelopes at different sites, for example a missing source lists files while
a missing image names its path. Raw output and backend diagnostics intentionally
remain dynamic. Qualification through the native chat and model is a separate
product gate.


## Rows with runtime-dependent content

The two builder failure reports (`part_check_failed`, `merge_conflict`) describe
the workspace and check that actually ran. Their envelopes may contain checks,
kept files, the other writer's file list, a retry, conflict paths and excerpts.
Fixed inputs and a scripted checker make two complete envelopes reproducible. Both tests
run the builder a second time on the same job and workspace and assert the resulting files.

The remaining field-level examples cover terminal job results, history or receipt facts.
A terminal result includes the accumulated history, review state and in some
paths timing measurements. Freeze the reason, boundary and decision to stop or
deliver; the measurements vary. The earlier helper and file tests cover
different shapes bearing the same reason where applicable.
