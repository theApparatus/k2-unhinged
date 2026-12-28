# K2 Unhinged component updater

The [release tool](../../packaging/component_update.py) builds and signs a set of Klipper, touchscreen and camera runtimes on a Mac. It can check a release against an inventory, emit notifications and stage verified archives. The command-line release tool stops at staging. An enrolled printer uses a separate local supervisor to activate and restore complete sets from its touchscreen. The service leaves boot slots, peripheral firmware and the upstream package feed alone.

**Hardware qualification is pending.** The simulator and disposable local installations exercise the transaction, including failed startup and recovery. The hardware-specific checks and OpenRC service sequence still need a controlled printer trial.

The current target is a K2 Plus (F008) with CFS 153. The updater accepts any CFS firmware number, and the enrolled inventory names the installed one. Each release must match the enrolled CFS revision, board, structure revision and Platform version exactly. Component updates never flash the CFS. The current inventory is supplied by the operator for offline testing. Before deployment, a trusted migration must verify the actual running files, locally patched driver, service overrides and hardware. An APK version alone cannot identify that installation.

## Run the offline checks

Use Python 3.11 or newer with OpenSSL 3 or newer on the path. On macOS, check that `openssl version` reports OpenSSL 3 or later. The system LibreSSL binary cannot perform these signing operations. The test suite uses temporary keys and synthetic inputs.

```sh
python3 -B -m unittest discover -s packaging/tests -p 'test_component*.py'
```

## Sign a reviewed set locally

Keep the Ed25519 private key on the Mac, outside the repository and build inputs. The signer accepts a single owner-only PKCS#8 PEM file with mode 0400 or 0600. Use a passphrase for the release key. The signer prompts for it in the terminal. The public key must be provisioned independently on the verifying machine. Keep it outside downloaded release files. Back up the key securely and establish a key replacement procedure before production use.

To generate a **new** key pair, set `KEY_DIR` to a new private directory outside the checkout. Run once. Do not regenerate a key during routine releases.

```sh
(
  set -eu
  umask 077
  mkdir "${KEY_DIR:?Choose a new external key directory}"
  openssl genpkey -algorithm Ed25519 -aes-256-cbc -out "$KEY_DIR/sign.pem"
  openssl pkey -in "$KEY_DIR/sign.pem" -pubout -out "$KEY_DIR/trusted.pub"
)
```

Prepare a clean `work/runtime/` directory from the reviewed ARM builds. Copy the contents of each runtime into its own subdirectory. Exclude service definitions, start scripts, local configuration, credentials, caches and device data. Retain required licenses. Use 0755 for directories and native executables and 0644 for regular data files. Links, group or world writable paths and unexpected files stop packaging.

| Directory | Required contents |
| --- | --- |
| `klipper/` | `klippy/klippy.py`, `klippy/.version`, ARM `klippy/chelper/c_helper.so` and the complete driver runtime |
| `touchscreen/` | ARM `k2-unlocked-screen`, `launch.py`, `backend/service.py`, `backend/component_client.py`, unlocked `integration.json`, PNG assets and the rest of the screen runtime |
| `camera/` | ARM `k2-camera` and the snapshot helpers used by the build |

The [bundle rules](../../packaging/component_updates/bundles.py) define the allowed paths. These checks validate file layout and ARM headers. They do not prove runtime completeness, working hardware support or provenance. Verify the builds against their source commits and test the set before signing.

Create `work/plan.json`. Replace the synthetic board, revision, Platform, commits and release details with reviewed values. The commits are maintainer declarations. The tool authenticates the actual bundle bytes with SHA-256 hashes in the signed manifest.

```json
{
  "sequence": 1,
  "version": "0.1.0",
  "notes": "Example component release",
  "target": {
    "model": "F008",
    "board": "TEST",
    "structure_revision": "0",
    "platform": "2.0.3",
    "cfs": "153"
  },
  "components": {
    "klipper": "1111111111111111111111111111111111111111",
    "touchscreen": "2222222222222222222222222222222222222222",
    "camera": "3333333333333333333333333333333333333333"
  }
}
```

Choose a new release directory on every run. Increase the sequence for every published change, including an expiry extension. The sequence determines release order. The displayed version is independent. The default lifetime is 30 days, adjustable with `--valid-days` from 1 to 90. Verification requires a correct clock.

```sh
python3 -B packaging/component_update.py sign \
  --plan work/plan.json --source work/runtime --output work/release \
  --private-key "$KEY_DIR/sign.pem" --public-key "$KEY_DIR/trusted.pub"
```

The output contains `components.json`, its detached signature `components.json.sig` and three archives named after their components. Signing never uploads them. It verifies the signature before publishing the directory locally.

## Review and stage

For a synthetic test, save this matching baseline as `work/inventory.json`. Zero hashes represent test data only. The inventory uses the SHA-256 of each installed **bundle**, whereas the plan uses source commits. Keep the inventory and state outside the feed. Use a dedicated stable state directory per installation so the highest accepted sequence and previous notice survive restarts.

```json
{
  "sequence": 0,
  "target": {
    "model": "F008",
    "board": "TEST",
    "structure_revision": "0",
    "platform": "2.0.3",
    "cfs": "153"
  },
  "components": {
    "klipper": "0000000000000000000000000000000000000000000000000000000000000000",
    "touchscreen": "0000000000000000000000000000000000000000000000000000000000000000",
    "camera": "0000000000000000000000000000000000000000000000000000000000000000"
  }
}
```

```sh
python3 -B packaging/component_update.py check \
  --local-feed work/release --inventory work/inventory.json \
  --state work/update-state --public-key "$KEY_DIR/trusted.pub"
```

Replace `check` with `watch` for terminal notifications. The first check runs after 30 seconds. Successful checks repeat every 12 hours. Missing releases and signed offers that are expired, incompatible or older also wait 12 hours. Temporary download and signature verification failures retry in five minutes. If a notice cannot be delivered, the watcher retries it within five minutes and rechecks the inventory before display. Only metadata and its signature are fetched. The watcher emits one JSON event per new offer on standard output. Stop it with Ctrl+C. A manual check always shows the current offer. Once public releases exist, `--github` can replace `--local-feed work/release` to read the latest release from `theApparatus/k2-unhinged`. Keep the component files on whichever release GitHub marks as latest, including future system releases, until separate feeds exist.

Review the version, changes, commits and size. Set `RELEASE_ID` to the exact reviewed ID. The following command stages the three archives under `work/update-state/staged/` without extracting or executing them.

```sh
python3 -B packaging/component_update.py stage \
  --local-feed work/release --inventory work/inventory.json \
  --state work/update-state --public-key "$KEY_DIR/trusted.pub" \
  --confirm "${RELEASE_ID:?Review the offer first}"
```

Staging checks the signature and release ID again and verifies each download and the complete set on disk. A partial download can be retried. Previously staged files must pass verification before reuse. If staging sees a newer eligible release, it records that sequence, refuses the older offer and requires another check and review. The first run with an older state file also requires a fresh check and preserves its sequence and previous notice. Signed metadata is stored beside the set. A staged directory alone never authorizes activation.

## Touchscreen installation

Open **Settings → System → Software updates**. The Home notice waits for an idle printer and appears once per release. Check manually at any time. Inspect the release version, the three source commits, size and release notes. **Install update** opens a second confirmation. **Restore previous version** has a separate confirmation bound to the previous set. Either choice restarts services. Keep the printer powered throughout.

The touchscreen adapter activates when the OpenRC environment sets `K2_UNHINGED_COMPONENTS=1` or the installed public key is present. It replaces the upstream update handlers for this installation, including the automatic package toggle. A missing supervisor disconnects update controls. There is no fallback to upstream installation.

The [supervisor](../../packaging/component_updates/supervisor.py) runs separately from the replaceable components. The private Unix socket at `/run/k2-unlocked/components.sock` accepts the touchscreen account via Linux peer credentials. It exposes only status, check, install and rollback. The account is trusted to collect physical confirmation. A compromised touchscreen account can issue requests. No remote API or G-code commands are provided.

Each change requires the exact selected ID, explicit confirmation and the current single-use token. Only one job can run. The service acquires K2 System's package lock and rechecks printer status before the switch. An interrupted UI request is resolved by reading status. The backend never resends a change automatically.

## First enrollment for an offline image

Use the [assembly tool](../../packaging/assemble_component_service.py) to prepare a **new** pair of directories for integration with an approved Unhinged image. It never rewrites an existing printer. An existing installation with local patches needs a verified inventory and **an updater-capable baseline touchscreen** for the restore path. Do not use the zero hashes from the synthetic example.

- Prepare the complete normalized baseline runtimes and independently approved inventory of their bundle hashes, target and sequence. Use the same builder for the hashes. Confirm the local driver, touchscreen and camera service overrides agree with the selected builds. Back up the original setup separately before migration.
- Use reviewed OpenRC scripts from the image for `k2-klipper`, `k2-camera`, `k2-touchscreen`, `k2-touchscreen-backend` and `k2-moonraker`. Supply the directory containing these five files as `--init`. Keep machine-specific settings and RTSP credentials out of it.
- The target needs writable UDISK (the normal `noexec` mount is supported), an executable writable system volume, Python 3.11 or newer, OpenSSL 3 or newer and disabled upstream package and firmware feeds. The release public key must be provisioned independently. The component service checks the model, Platform and storage. Board, revision and CFS firmware identity come from the trusted enrollment inventory. After an independent CFS firmware update, verify the new revision before enrollment and rebuild the release for that target. Live status reports the address and slots, not the firmware revision. The updater reads the address from live status and never stores it, because a CFS firmware update can change it. Neither the inventory nor live status names the motor firmware. Record it with the release tests and check it by hand before enrollment. For a single CFS at address 2, the physical slots 2A through 2D have indices 4 through 7. The external spool has index 8.

```sh
python3 -B packaging/assemble_component_service.py \
  --source work/baseline --inventory work/approved-inventory.json \
  --init work/image-init --public-key "$KEY_DIR/trusted.pub" \
  --system-free-bytes "$AVAILABLE_BYTES" --system-free-inodes "$AVAILABLE_INODES" \
  --output work/enrollment
```

Use the available byte and inode counts for the target system filesystem. Include any other overlays in the budget with `--extra-system-bytes` and `--extra-system-inodes`. For a coordinated MCP installation count the complete MCP overlay and use `--with-mcp`. The report in `capacity.json` accounts for the system overlay, two additional sets at the baseline size, extra overlays, an 8 MiB reserve and 256 spare inodes. This includes space for the current, rollback and trial generations simultaneously. Without the two available capacity arguments the report is an estimate with `capacity_checked=false`. Do not approve migration from an estimate alone.

The [capacity checker](../../packaging/component_updates/capacity.py) counts each path separately, including links. During installation the service measures the whole expanded candidate before extracting its files, then checks space again as it writes. Low space leaves the retained generation intact. Opaque archives on UDISK keep a separate 32 MiB reserve.

### Storage and migration

The following are printer filesystem paths. The assembler produces two separate trees for the same installation.

- The `rootfs/` overlay places the `current` link and immutable releases under `/usr/lib/k2-unhinged/components` on the system filesystem. The managed camera needs both snapshot helpers. Five init scripts use the selected release, preserving existing settings in `conf.d`. The independently managed public key remains `/etc/k2-unhinged/components.pub`.
- The `udisk/` output places only the inventory, activation journal and protected updater state under `/mnt/UDISK/.k2-unlocked/system/unhinged/state`. Archives are staged here as data. The updater never changes mount options or runs code from this volume.
- Existing installations using the experimental UDISK runtime paths must first return to an idle, verified generation. Back up the original runtime, approved inventory, signing trust, both slots and the entire state directory offline. Reassemble the selected baseline from its exact approved bundles. Carry forward the highest release sequence and signed check receipt. Keep the old rollback set in the offline backup. Never mix the old activation journal with a newly generated baseline, reset the replay counter, or overwrite an existing enrollment. An old `current`, `releases` or `.managed` under the UDISK updater root blocks startup.
- Preserve ownership, modes, relative links and file times when integrating the offline image. Klipper recompiles its C helper if a source file is newer than `c_helper.so`. Enrollment, activation and recovery normalize verified runtime files to one timestamp. Never overlay these files onto a running printer. Restoring a pre-migration installation requires the matching backed-up system and state, including its release history.

### Coordinated MCP image

Pair the updater's `--with-mcp` output with the MCP image builder's `--coordinated` output on both slots. Use the same approved target, account mapping and daemon binary in the image review. Keep the private MCP state and TLS credentials outside component releases. A standalone updater refuses a detected uncoordinated daemon.

The joint image must provide the root-owned files `/etc/k2-unhinged/components-require-mcp`, `/etc/k2-unhinged/mcp-coordinated` and `/etc/k2-unhinged/mcp-binary.sha256`. The updater checks the daemon digest, service identity, protocol 2 declaration and local gateway health. Both the initial and replacement touchscreens require the paired control gateway, action policy and pairing modules. Missing or incompatible files stop a switch before any service is stopped.

The early boot guard creates the root-owned `/run/k2-unlocked/mcp-maintenance.lock` before MCP starts. It stays empty until recovery and gateway checks succeed. An active MCP request holds a shared lock. A busy reader prevents activation. During a switch the updater takes an exclusive lock and clears the readiness bytes before stopping printer services. The same inode remains locked through verification, rollback and service resumption. Only a verified idle journal and a ready gateway permit reopening. Process interruption leaves admission closed until successful recovery. Remote emergency controls are not available through this path during maintenance. Keep physical controls accessible.

## Health gates and recovery

1. Confirm idle, no loaded or paused print, no active calibration, manual loading or other local operations, no movement, saved settings, ready motors, healthy CFS communication and consistent filament sensors. The current policy requires one CFS, automatic RFID reads disabled and no active brushing or probing. All heater targets and power outputs must be zero. Nozzle and chamber must be below 60 °C and bed below 65 °C. Unknown or stale readings block the change. The driver counts cable errors since its last start. Old errors do not block a change. Each check watches the connection for ten seconds and refuses if any error count changes, no reply arrives or a fault is active.
2. Verify the staged signature and all archives again. Materialize files only in the allowed component paths. Verify the active tree and the chosen set. Block Moonraker submissions, check Klipper directly and stop services. Record the transition durably before changing the single `current` link under `/usr/lib/k2-unhinged/components`.
3. Start the selected services. Confirm process paths, the touchscreen backend connection, motor and CFS readiness and camera policy. A configured RTSP listener must challenge unauthenticated requests and retain its private credential file. Otherwise leave RTSP off. Recheck file integrity before committing the inventory and resuming submission.
4. A failed trial selects the verified original set and checks it before reopening jobs. An interrupted operation is recovered by the independent service or the early boot guard. Once resuming jobs has begun the new selection is committed. Recovery finishes that step without interrupting a new print. If recovery fails, leave submissions blocked and investigate the journal before retrying. Never delete pending records to force completion.
5. Manual rollback consumes the one retained previous set and preserves the highest release sequence. A subsequent upgrade needs a fresh check and confirmation. Cleanup retains the current and previous trees, preserves unrecognized or altered directories and leaves signed staging files for verification.

## Integration checks

Run the packaging tests above, then supply the matching touchscreen checkout. The cross-repository tests use a temporary local Unix socket and simulated printer controls. They exercise install, restore and failed startup with disposable signing keys.

```sh
python3 -B packaging/test_touchscreen_update.py "${TOUCHSCREEN_CHECKOUT}"
```

Run the touchscreen host and ARM package checks in its repository. Validate startup recovery, correct hardware identity, camera authentication and service behavior on each supported device before distribution. Never assume that a valid package proves hardware safety.

## Separate full firmware phase

Keep recovery SSH in the future RAM installer. Honor the SSH enable switch, authorized keys and password-login policy. Leave SSH off if policy cannot be verified. Indicate active recovery access, disable forwarding and close SSH on success. Preserve authorized access if installation stops. Network failure must leave offline installation available. Qualify recovery for each supported CFS revision before allowing system writes.
