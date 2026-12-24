# Tasks: Pipecat, and an agent that is not order-agent

Each task: write the tests, see them fail, write the code, see everything pass, commit.

- [x] T001 Move the folder reader to `adapters/folder.py`; `Recording.framework`; `driver: pipecat` in the configuration
- [x] T002 [US1] Pipecat recorder (observer): context messages as items, caller audio, errors written down (SC-003)
- [x] T003 [US2] Pipecat transcript driver: one model step, tools captured, never run
- [x] T004 [US3] The clinic example: agent, scripted caller with the recorder, configuration
- [x] T005 [LIVE] The example's path: record, import, check, draft, verify, approve (measurement copy), 10 runs unfixed and 10 fixed (SC-002); FR-001 diff (SC-001)
- [x] T006 The guide (`docs/new-agent.md`), README, review, findings fixed
- [x] T007 The Milestone 1 test on order-agent's Pipecat head: before the fix 7/20 failed, after 20/20 passed (research.md)

## Phase 1: Convergence (2026-12-24)

A re-check against the spec: 68 small breaks of the Pipecat recorder and transcript driver (33 caught) and an
independent review that drove the recorder with Pipecat 1.19's own messages and read Pipecat 1.17 (order-agent's).
Each task: the test first, seen failing on the code before it (or catching the break it names), then the code.

- [x] T008 [US1] A tool whose handler raised, one that was cancelled, and one whose result never arrived are recorded as failed: Pipecat puts a stand-in text in the context, and only its result frame says the handler raised per US1.1, edge case "a tool call with no result" (bug)
- [x] T009 [US1] The same message object appended twice (a constant nudge) loses no line: a message is known by how many times it has appeared per edge case "a frame passes many processors", "context replaced or trimmed" (bug)
- [x] T010 [US1] A speculative context (Pipecat's guess at the caller's line before the turn ends) is not recorded per US1.1 (bug)
- [x] T011 [US1] A context rebuilt from copies is matched by content and said in `gaps`, not written twice per edge case "context replaced" (bug)
- [x] T012 [US1] A change of the agent's tools during the call is written, so `import` lists it, as the README says per README "What a record lacks is said" (bug)
- [x] T013 [US1] Pinned: background tools (started, progress, final, an unknown call's final), a result that only mentions async_tool, a placeholder written once where it first was, text parts only, a call without arguments, each audio frame once through a real pipeline, audio whose format changes, nothing after the end, a gap said once per US1.1, US1.2, plan "Review focus" 1-2 (unpinned)
- [x] T014 [US2] Pinned: the last step to a tool never runs it when called straight; a call recorded at two steps counts once; a reply of only tool calls ends the step; an error sent downstream; words trimmed, the model's name kept; the agent's tools, tool choice and JSON arguments reach the model; an agent that cannot be built at run time; an audio test, a model that is not a Pipecat service, a lost argument per US2.1, US2.2, FR-003, plan "Review focus" 3-4 (unpinned)
- [x] T015 plan.md and the spec's assumption: three processors, and the methods that run tools; the recorder's docstring per plan.md (doc)
- [x] T016 [US1] A second review of T008-T012, driving the recorder with Pipecat's own aggregators: messages are matched in order against the context's previous frame (a nudge repeated after a trim lost a caller line); copies only as a leading run (a Flows reset lost a new "yes"); only the call's own context is recorded (a second model's gave false gaps and lines); Pipecat's failure words mark a result failed also when seen before its frame; the cancel frame, which the words cover, is no longer read per US1.1, edge cases (bug)
