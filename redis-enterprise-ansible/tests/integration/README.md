# Opt-in disposable OpenShift tests

Use a separate reviewed revision with an isolated sandbox, real approved inventory, fresh action-specific controller attestations and an external seeder for the synthetic key. Only the runner identity should see the read-only credential mount. Provision the REC first. Start with the disposable reference cache absent. Confirm no other DB shares its route or credentials.

From the project root on the controller, with the isolated virtual environment active, run

```bash
REDIS_DISPOSABLE=approved python -m pytest tests/integration -q -s --tb=no
```

Controller evidence must include disposable and test_label_change permission. The first deploy must report a positive count, the second zero. Verify the application path, then change only the synthetic cache owner label with a resource version precondition. Confirm drift, restore that label in finally, deploy again and verify. The runner must have deployment, drift and verification approvals covering the window. If interrupted with the test label present, review metadata and restore the original owner through the platform controller before resuming. No cleanup is automatic.

For a separate disruptive rehearsal add REDIS_DISRUPTIVE=approved and select one case with `-k certificates`, `-k restore` or `-k failover`. Require the corresponding disruptive permission and a live external change coordinator. The session catalog must already have a reviewed cross-site pair for failover. Start with an empty completed list. The coordinator atomically updates the controller evidence after each confirmed step while the witness holds the lease. The tests observe the certificate fingerprint change, isolated synthetic restore bytes and TTL, or new-site client path after failover. They measure elapsed time, compare the recovery point and report safe coverage. Fail if a step is missed or the window closes. The tests do not themselves rotate a CA, import a backup, change routing or promote a database. There is no working site adapter or environment bundled here.
