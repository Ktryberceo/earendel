# EAR-102 D02 — current native/source development bundle

Qualified frozen clean source commit4179151e7f7bb5aa88edc0561b32daede2ec0ae4.
This is a NEW ad-hoc signed isolated development copy, not a distributed ZIP,
Gatekeeper/notarization result or observed native frontend workflow.

App: /private/tmp/earendel-ear102-developer-20261010/Earendel EAR102 D02 Projects Dev.app.
Qualifier/evidence: /private/tmp/earendel-ear102-developer-20261010/validation-d02-native-current.

## Actual checks

- Current five Swift files compiled into a new executable, including
  DeveloperWindow.swift; the old081 native binary was not inherited.
- Host source509/509 PASS70.421s; actual bundled Python509/509 PASS79.941s outside
  the repository with bytecode disabled. Command wall times70.737/80.481s.
-65 mapped Resources match the frozen source and exact external harness bytes.
-1737-file sealed bundle unchanged before/after tests; deep strict signature
  verification passes before and after use by the qualification tests.
- Frozen source/harness/live tracked bytes and transformed native sources match
  before/after; qualification HEAD stayed clean and unchanged.
- JavaScript3, compiled ChatPolicy check and14 shell syntax checks PASS.
- All11 older sealed DEV app copies match their retained manifests unchanged.
  Original native-fixture.json bytes are unchanged; no owned listener switch.
- Qualification subprocess groups are reaped; no UI, inference, bootstrap,
  cloud/distribution/notarization or shared-service action performed.

Native fixture differences exist ONLY in separately transformed native build
copies: ports47521/47522, prepared runSetup return0, chat token read from private
fixture path rather than sign-in, separate native key path, and denial of both
production/fixture chat ports in preview navigation. Exact provenance lists each
transformation and source/compiled hash. The source/test harness remains the
unaltered git archive. The unique bundle ID is
com.formray.earendel.ear102d02projectsdev. No token/key file was created or embedded
by qualification; native fixture authentication must be prepared privately before
starting the isolated listener/app.

## Hashes

- summary.json: eeaff9aecab4f2a0770f2ad29c69276b2cbaedc68d9dc67ba3592b883e50cf1a
- sealed-manifest.json: 07757c5b05c1a9c21a80af41f0618016582eb3b7fa66173de01fa4cea70b2d69
- compiled native binary: 6ef438b82d5fc3ed432a675869fef3779d7a0a6d7e0d529e497bb22756d822aa

## Remaining next gate

Activate only this new owned fixture after verifying idle queues, preserve the
old listener/resources and shared stack, then exercise the actual native picker,
copy/preview/Stop/recovery and F01–F03 generation/form/API/keyboard/responsive
workflow against the frozen prospective fixture. Post-native-use bytes/signature
must be checked again. Native interaction, generated frontend and D03 generated
backend/migration acceptance are unproven. D01/Snake requirements remain retained;
stable0.1.21 is unchanged and no version has been delivered.
