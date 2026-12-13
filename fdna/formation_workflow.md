# Evidence-bound formation FDNA preparation

The formation adapters are additive. They do not modify selected networks,
execution/capacity arithmetic, scoring, scheduling, or the FDNA equations.
Formal data and generated artifacts are local inputs, not bundled examples.

1. Run `python -B -m fdna.formation_source --source SOURCE --output NEW_DIR`.
   This checks the published native sources, current input/verifier hashes,
   independently reconstructed execution/capacity, and candidate projection.
   Native OWL evidence is read; HermiT is not rerun.
2. Run `python -B -m fdna.formation_task_outputs draft --projection PROJECTION
   --source SOURCE --output NEW_DIR`. This creates task-conditioned output
   candidates. A shared physical partner does not merge different task outputs.
3. Review the node identities, metrics and dependencies explicitly. The draft
   cannot auto-approve itself. `check` and `compile` use `--review REVIEW` with
   the same source/projection arguments. Pending decisions block compilation.
4. After compilation, run:

   ```powershell
   python -B -m fdna.formation_simulation --structure STRUCTURE_DIR --projection PROJECTION --source SOURCE --config-output NEW_CONFIG_DIR --output NEW_SAMPLE_DIR
   ```

The structured-SE protocol uses existing `NetworkGenerator` mechanisms,
balanced synthetic intrinsic profiles, designed normal/single/double/all-root
impairment cases, three environment levels, and bounded small perturbations.
Same-UID same-role outputs share a fixed intrinsic profile; task conditions and
outputs remain separate. Entire base cases, including all repetitions and
environment variants, stay in one train/holdout split. Profiles do not come from
precision, chain scores, capacity, time or cost. This version fixes its numerical
protocol explicitly; changing its assumptions requires a new declared protocol,
not silently editing an artifact under the same version.

`samples.json` contains observed `node_values` and noise-free `predictor_values`
in the existing `fdna.network_workflow` sample contract. The selected network
must also be supplied to that downstream application; a corresponding fit
configuration is still required. This preparation does not fit alpha/beta or
approve a fitting result. `baseline_se.json` is an explicitly selected nominal
noise-free simulation reference, not a fitted FDNA prediction.

Generation reports expose below-parent outputs and base-FDNA RMSE lower bounds.
With one parent and nonnegative beta, the base FDNA equations cannot predict
below the parent. Do not alter the samples or formulas to hide this mismatch.
An additive extension, if used later, must be declared and separately assessed.

All output directories must be new. Review/compile/generation stages bind source
versions and preserve the distinction between structure-ready, samples-ready,
parameters-fitted, identifiable parameters and numerical-analysis readiness.
Relay paths remain channel conditions, with no independent relay SE or simulated
relay degradation. Capacity-inside effectiveness is unchanged by concurrency.

Relevant tests:

```powershell
python -B -m unittest tests.test_formation_source tests.test_formation_task_outputs tests.test_formation_simulation
```

These are synthetic arithmetic/contract tests, not fresh OWL acceptance or proof
that the simulated dependency relations are empirically established.

## Fitting and dependency sweeps

The later stages are implemented in:

- `workflow_tools/run_formation_fdna_fits.py`: runs the declared base-then-delta
  comparison, independently checks predictions, evaluates exploratory clamps,
  and losslessly archives the large native reports.
- `fdna/formation_dependency_sweep.py`: consumes a published fitting package,
  evaluates dense 0-100 node-SE curves, and exports coverage-aware responses.
- `workflow_tools/render_formation_dependency_examples.py`: derives review tables
  from bound sweep/structure inputs and exports Chinese PNG/PDF examples.

The stage entry points now also have a configured serial controller in
`workflow_tools/run_formation_analysis.py`. The fitting runner creates its root
publication manifest after model/environment coverage and archive acceptance.
Joint collection/source packaging, scoped rule instantiation, fitting inputs,
stage revisions and report assembly have production interfaces. **A fresh formal
15-task controller acceptance run has not been executed.** The historical
experiment's manually supplied release remains historical evidence.

See [controller implementation and limits](../docs/task-flow/formation-controller-implementation.md)
for the read-only preflight, actual run/resume commands and validation boundary.

The concrete gap list and acceptance plan are in
[15-task end-to-end gaps](../docs/task-flow/formation-end-to-end-gaps.md).

Validation for the fitting/sweep code snapshot:

```powershell
python -B -m unittest tests.test_formation_dependency_sweep tests.test_formation_fit_review tests.test_fdna_network_workflow tests.test_fdna_fitting tests.test_fdna_generation_delta_diagnostics
```

On 2026-12-13 this command executed 63 tests successfully. It is a component and
contract test subset, not a new full formation run or fresh HermiT acceptance.
