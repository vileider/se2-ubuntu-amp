# Space Engineers 2 dedicated server on Ubuntu with AMP

Run a headless **Space Engineers 2 4.0.0.3169** server with Y51 SE2 Online on Ubuntu 24.04 x86-64. The initial installation uses Y51 0.18.5. **Status → Update** installs the [compatible Linux release](#update-the-plugin-from-the-amp-panel). CubeCoders AMP manages the Linux process, console commands, player count, world saves and shutdown. Players use the matching Y51 client plugin. This is an unofficial community port.

The original deployment hosted a world in Docker, accepted an in-game LAN connection, saved on shutdown and loaded an imported world with a planet. The server runs with .NET 10 and Pulsar for Linux. LinuxCompat2 and native wrappers still use components from the Windows game runtime. The installation below reconstructs that deployment from upstream downloads on your own host.

## Create a fresh instance from AMP

Use an Ubuntu x86-64 AMP target with Docker enabled. The **Space Engineers 2 Online (Y51, Panel Install)** template uses the published [Linux container image](https://github.com/vileider/se2-ubuntu-amp/pkgs/container/se2-ubuntu-amp). The image contains the Linux tooling. You supply the SE2 **4.0.0.3169** standalone runtime from your own [Y51 download](https://se2-online.yellow51.dev/#downloads).

1. In ADS, add `vileider/se2-ubuntu-amp:main` under **Configuration → Instance Deployment → Configuration Repositories** and click **Fetch Latest**.
2. Create a new instance using **Space Engineers 2 Online (Y51, Panel Install)**. AMP pulls the image. Open the new instance and keep the game stopped.
3. On your computer, name the standalone ZIP `se2-standalone.zip`. The ZIP needs `runtime-manifest.json` and the `runtime/` folder at its root or together inside one top-level folder. In the instance's **File Manager**, upload the ZIP to `SpaceEngineers2`. Create that folder if it is absent. Wait for the upload to finish.
4. Click **Status → Update**. AMP verifies and imports the game files, then runs the Y51 and add-on update stages. Click **Start** once the update finishes and look for `SE2_HOSTING_READY` in **Console**.

Allow space for the ZIP, the extracted runtime and temporary build files. After a successful update you can delete the uploaded ZIP in File Manager. Later updates reuse the installed runtime. This template has its own AMP application ID so existing instances retain their current template and saved worlds.

## What you need

- Ubuntu 24.04 x86-64, Docker Engine, CubeCoders AMP with Docker instances enabled, Git and Python 3.12.
- A standalone server with the SE2 **4.0.0.3169** runtime from yellow51. An existing extracted 0.18.4-standalone.1 runtime works for this build. For a new download, sign in with Steam and extract 0.18.5-standalone.1 into a private directory. The build script fetches the pinned public Y51 source. [Y51 downloads](https://se2-online.yellow51.dev/#downloads)
- Internet access for the initial build and Steam networking. Game files, credentials and saves stay on the host. Allow enough free space for the extracted standalone, a second instance copy, build files and Docker layers.

## Add mods and plugins from AMP

Save and stop the game before applying template v7. In ADS, open **Configuration → Instance Deployment**, make sure **Configuration Repositories** includes `vileider/se2-ubuntu-amp:main`, and click **Fetch Latest**. In **Instances**, use **Update Instance** on the SE2 tile, or **Refresh Configuration** in its context menu if available. Once the task finishes, reopen the instance. **Configuration → Space Engineers 2** contains the horizontal tabs **Serwer**, **Świat** and **Dodatki**. The maintained template uses the published AMP image on GitHub Container Registry.

If ADS cannot find the template under `--main` or your existing instance uses the local KntSE2 template, you can recover using the **ADS File Manager**. Download [the offline v6 recovery page](updates/repair-panel-v6.html) with GitHub's **Download raw file**, open it locally, and follow the instructions using the three current configuration files from your stopped instance. It builds a ZIP on your computer, preserving the instance settings, and includes the verified launcher. After applying it, add and update mods directly inside the instance.

If ADS reports `DeploymentTemplates/--main/y51-se2config.json` during **Update Instance**, stop the game and wait for its final save, then run the following on the Ubuntu host. Replace `MySE201` with the existing instance directory name.

```bash
t=/home/amp/.ampdata/instances/ADS01/Plugins/ADSModule/DeploymentTemplates/vileider-se2-ubuntu-amp-main
sudo -u amp git -C "$t" pull --ff-only origin main &&
  sudo -iu amp python3 "$t/repair_instance_template.py" MySE201
```

The helper backs up changed panel files in the reported directory and checks the installed controls and launcher. It restores a running panel after the repair. After `SE2_TEMPLATE_V6_OK`, reopen the instance (start its panel from ADS first if it was offline).

For an instance whose `Meta.OriginalSource` is `LOCAL-KntSE2-main`, append `--migrate-local-source` to the repair command above. Run it from the existing public ADS template checkout. This also updates the instance's source setting and checks it after restarting the panel.

To select a saved world in this instance, set **Świat startowy** to **Istniejący zapis z profilu** and enter its folder name under **Nazwa świata**. For the November test use `Witamy na Verdure november`. The launcher checks the save in `profile/AppData/SaveGames` before asking Y51 to open it.

1. In **Configuration → Space Engineers 2 → Dodatki**, find **Mody Steam i pluginy GitHub/SE2PL**. Click **+**, paste one public GitHub repository URL, Steam Workshop link or ID, or SE2PL plugin link per entry, then save the list.
2. With the game stopped, **Status → Update** runs the Y51 updater and refreshes the selected server DLLs. Click **Start** once the update finishes. Startup also installs newly selected add-ons. Ordinary restarts reuse the verified versions on disk. Removing an entry and restarting removes it from the launch arguments.
3. The game console reports the resolved names and any failed checks. A failed server DLL update leaves the previous verified selection available for the next start.

### Publish a server add-on

Create a separate public GitHub repo for the mod. Commit its Linux-headless-compatible SE2 plugin DLL and a UTF-8 file named `se2-addon.json` at the root of its default branch. Publish them together. An existing template v6 instance can install the mod directly from its repository URL.

```json
{
  "schema": 1,
  "name": "Example plugin",
  "version": "1.0.0",
  "dll": "dist/1.0.0/Example.dll",
  "sha256": "<64 lowercase hexadecimal digits from sha256sum>"
}
```

Use a repo-relative DLL path, publish one DLL per manifest (up to 4 MiB), and keep each version at its own path. Select only repositories whose owners you trust to run code on your server. SHA-256 verifies the downloaded bytes against the author's manifest. When releasing a new version, update the version, path and digest. Steam items go through Y51. GitHub repos without a native manifest can be resolved through Pulsar PluginHub-SE2. The original Verdure 9P package retains its v5 pin for compatibility.

Paste an SE2PL plugin page such as `https://se2pl.dev/plugins/se2shipyard`. AMP verifies the catalog signature and package SHA-256. Template v7 approves Shipyard 1.0.1 on SE2 4.0.0.3169. The compatibility test covers loading the plugin and starting a headless world. Shipyard's in-game interface runs on the client. A newer package requires another compatibility test before approval. SE2 Online continues to update through the existing AMP release channel.

The list manages its own selections. Existing manual settings and the original Pulsar profile are preserved. Y51 also loads mods embedded in a world save, so removing a Workshop entry from the panel alone may leave that mod active in an existing world.

## Recover a contract from the AMP console

This optional server-side build targets Y51 0.18.5 with SE2 4.0.0.3169. The installer needs the existing instance, Git and access to the Docker daemon as the AMP service user. It compiles against the game's local assemblies with the pinned SDK. Clients can keep Y51 0.18.5.

Stop the game in AMP and wait for its final save. With the template installed in ADS01, run the following on the Ubuntu host as root. Substitute your AMP instance name for `MySE201`.

```sh
sudo -iu amp bash -c 'cd ~/.ampdata/instances/ADS01/Plugins/ADSModule/DeploymentTemplates/vileider-se2-ubuntu-amp-main && git pull --ff-only origin main && python3 install-contract-admin.py MySE201'
```

After `SE2_CONTRACT_ADMIN_OK`, start the game. Use the server's **Console**. These commands also work for a previously seen offline player whose identity exists in this world.

- `contract list BiKey beacon` lists matching IDs, names, sectors and states. Use `contract list BiKey` to see every contract when the host uses another language.
- `contract complete BiKey <ID>` completes the selected contract and requests a world save. Replace `<ID>` with a listed number. A unique matching contract name also works. For nicknames containing spaces use the player's SteamID64.
- Wait for the confirmation **Zapisano świat po ukończeniu**. Repeating the same command for a completed record leaves the rewards alone.

Completion uses the game's terminal reward operation, including credits, physical items, block unlocks and sector progression as defined by that contract. In faction mode the native reward can reach multiple faction members. Check which contract was previously finished before using this on a rollback. Past payouts missing from the recovered contract history cannot be detected. The command requires a loaded issuing terminal and refuses ambiguous contracts, mixed progress within the group, conflicts with another active group, global contract sharing and repeatable contracts.

The normal **Status → Update** button installs the published AMP release. The optional contract-admin installer above supports the 0.18.5 base only. On newer releases use the separate [SE2 Mission Recovery add-on](https://github.com/vileider/se2-kemik-recovery) for mission recovery from the AMP console.

## Update the plugin from the AMP panel

With the public template, select **Fetch Latest** in ADS once, then use **Update** on the instance tile to load its new template. For an installation created from the original local template, apply the migration below first. The existing runtime image already includes Python.

When you want to install an update, stop the game in AMP and wait for the final save. Inside that game instance, click **Status → Update**, then **Start** when the update task completes. Look for `SE2_HOSTING_READY` and join with the matching Y51 client. Repeating **Update** on the installed release reports its version and keeps the previous backup.

The updated button selects the Linux Havok channel for SE2 4.0.0.3169. It validates the engine, ZIP, DLL and native bridge hashes. A single switch selects both binaries for the next **Start**. Y51 discovers the bridge alongside the selected DLL and respects the existing `Network.HavokMultithreading` and `Network.HavokThreads` settings. Look for `havok-mt: enabled across ... threads` in the console.

To roll back, stop the game and rename `Plugin/Y51_SE2Online.dll.previous` to `Plugin/Y51_SE2Online.dll`. Preserve the symbolic link when the previous release is a pair, so the rollback selects both binaries. Match the client version to the restored plugin.

Instances with an older pinned updater need to refresh their template or run the managed update-stage helper below once. The standard channel remains available to old buttons.

### One-time setup for the original LOCAL/KntSE2 template

In ADS, add `vileider/se2-ubuntu-amp:main` to **Configuration Repositories** and select **Fetch Latest**. On the host, run the following commands for a default ADS01 installation. They copy just the button definition into the template used by the existing instance.

```bash
(
  set -eu
  templates=/home/amp/.ampdata/instances/ADS01/Plugins/ADSModule/DeploymentTemplates
  local_template="$templates/LOCAL-KntSE2-main"
  sudo -u amp install -m 644 "$templates/vileider-se2-ubuntu-amp-main/y51-se2updates.json" "$local_template/y51-se2updates.json"
  sudo -u amp sed -i 's/^App\.UpdateSources=\[\]\r\?$/App.UpdateSources=@IncludeJson[y51-se2updates.json]/' "$local_template/y51-se2.kvp"
  sudo -u amp grep -Fx 'App.UpdateSources=@IncludeJson[y51-se2updates.json]' "$local_template/y51-se2.kvp"
)
```

Then click **Update** on the instance tile in ADS to apply the template. Use **Status → Update** inside the instance for subsequent plugin updates.

### Existing instance still reports that updates are unsupported

If the public template has update stages but the instance's `GenericModule.kvp` still contains `App.UpdateSources=[]`, stop the game from its AMP panel and wait for the final save. Select **Fetch Latest** in ADS to download the helper. For a standard ADS01 installation, run this on the Ubuntu host, replacing `MySE201` with the instance directory name.

```bash
sudo -iu amp python3 /home/amp/.ampdata/instances/ADS01/Plugins/ADSModule/DeploymentTemplates/vileider-se2-ubuntu-amp-main/enable-panel-update.py MySE201
```

The helper backs up `GenericModule.kvp` next to the original. It installs the stock stages on a new setup, or refreshes the existing managed Y51 download while preserving local stages. It changes the configuration while the instance panel is stopped. If the panel was running, the helper restarts it and checks the stages inside the container. After `SE2_UPDATE_STAGES_OK (container)`, open the game instance and click **Status → Update**. If the check reports `offline instance`, start the instance in ADS first.

### Automatic Linux releases

The [Linux release workflow](https://github.com/vileider/se2-ubuntu-amp/actions/workflows/y51-channel.yml) checks for dedicated-server releases twice an hour. Operators can also trigger a check with **Run workflow**. The workflow locates the release commit in the upstream repository and builds each channel that needs the new version. The isolated Linux runner labelled `se2-y51-build` provides .NET 10, g++, Python and a read-only copy of the pinned game assemblies at `/references/Game2`. The game assemblies stay on the runner. A Linux smoke test loads the DLL and checks the headless platform, profiler, console and save methods.

Only verified ZIPs and checksums reach the update channels. Older **Status → Update** buttons use the standard channel. The Havok updater uses the paired channel and installs the Y51 DLL and native Linux bridge together. The workflow publishes independently of the running game. The operator chooses when to stop the game and click **Status → Update**.

A failed check leaves the last working package available. The workflow log identifies changes that need review, such as a new game build, plugin content, dependencies or a Linux patch that no longer applies. GitHub can delay scheduled runs. The AMP build does not have the upstream signing key. From Y51 0.18.15, clients may show the author's **Modified server** notice when joining.

### File Manager fallback for 0.18.4

1. Download and unzip [Y51-SE2Online-0.18.5-AMP.zip](updates/Y51-SE2Online-0.18.5-AMP.zip) on your PC. It contains the Linux-patched DLL and the upstream license. The DLL's SHA-256 is `743c11fe1695815ca8619e6430876ebf9d4574aba8eca97b63a9f2447b8ef69b`.
2. Click **Stop** in the game instance and wait for the final save. In **File Manager**, open the existing `SpaceEngineers2/Plugin` folder (or `Plugin` if the file manager opens inside the game directory). Rename `Y51_SE2Online.dll` to `Y51_SE2Online.dll.0.18.4.bak`, then upload the extracted `Y51_SE2Online.dll` into that same folder.
3. Click **Start**. Wait for `SE2_HOSTING_READY`, then connect with a **0.18.5 client** and check the saved world. If startup or joining fails, stop the game, move the new DLL out of the plugin folder, restore the backup's original name, and reconnect with a 0.18.4 client.

The two releases use the same engine build. A comparison of the plugin build outputs found identical Harmony, dependency metadata and all 341 content files. This upgrade works with the existing AMP image, including the streaming-radius variant. For a Windows client installed manually, close the game and extract yellow51's **compiled client 0.18.5** over the current client folder, including its Content directory. [Player downloads and instructions](https://se2-online.yellow51.dev/#downloads)

## Install on the AMP target

Run these commands as the Linux user who owns the standalone files. The example assumes the extracted folder is called `standalone` and contains `runtime/` and `runtime-manifest.json`. The image must be built on the Docker daemon used by the AMP target.

```bash
git clone https://github.com/vileider/se2-ubuntu-amp.git
cd se2-ubuntu-amp
sudo docker build -t local/se2-y51-amp:0.18.4-r2 .
python3 prepare-runtime.py --sudo-docker \
  "$HOME/Downloads/standalone" \
  "$HOME/se2-stage/SpaceEngineers2"
```

Preparation verifies the engine, checks out the pinned Y51 commit, applies the Linux patch and stages a new instance directory. A successful file check prints `SE2_AMP_FILES_OK`. The first in-game connection is the end-to-end test.

1. In the ADS controller, add `vileider/se2-ubuntu-amp:main` to **Configuration Repositories** and select **Fetch Latest**. Create a Linux Docker instance using **KNT / Space Engineers 2 Online (Y51)**. Keep the game stopped until its files are in place.
2. Copy the prepared directory into the new instance. For a standard installation using the system account `amp`, replace `MySE201` below with the instance's actual directory name. The copy requires an empty destination so it cannot overwrite a running world.

   ```bash
   (
     set -eu
     inst=/home/amp/.ampdata/instances/MySE201
     sudo test -f "$inst/AMPConfig.conf"
     stage="$HOME/se2-stage/SpaceEngineers2"
     sudo test -s "$stage/Game2/SpaceEngineers2.dll"
     incoming=$(sudo mktemp -d "$inst/.se2-install.XXXXXXXX")
     sudo cp -a -- "$stage" "$incoming/SpaceEngineers2"
     sudo chown -R --reference="$inst/AMPConfig.conf" "$incoming/SpaceEngineers2"
     sudo mv -T -- "$incoming/SpaceEngineers2" "$inst/SpaceEngineers2"
     sudo rmdir -- "$incoming"
   )
   ```

3. In **Configuration → Serwer**, set the session name, optional password and player limit. **Widocznosc w katalogu Y51** controls public listing. AMP writes that choice into `state/server.json` whenever the game starts. In **Swiat**, choose a world name and the starting scenario for a new world. `EmptyWorld` starts empty.
4. Assign **UDP 27016** for the game and **UDP 27017** for the Steam query. If the game port changes, use the next port for queries. Click **Start** and wait for `SE2_HOSTING_READY` in the console. This means the current process reports a loaded world and a Steam server identity. In the Y51 client choose **Multiplayer → Direct connect** and enter the Ubuntu host address and game port.

## Saves and operation

To save the current world while people are playing, open **Configuration → Świat → Zapisz świat teraz** and click the switch once in either direction. In **Console**, wait for **Zapisano świat** followed by the world name. Y51 emits this acknowledgement after the native save and resume state have been written. A second click requests another save. Wait for the acknowledgement before clicking again. An existing switch position at startup does not request a save. On an older template, the console command `save` already works. **Stop** also requests a final save.

Under **Configuration → Serwer → Promień synchronizacji**, enter a radius in metres (1000–1000000), or `0` for the entire world. A blank field keeps the value in `state/server.json`. Restart the game to apply the change. Template v4 supplies this setting through its bundled panel launcher.

Use **Stop** in AMP for a final save. Look for `Potwierdzony zapis koncowy: True` in the console. Back up both `SpaceEngineers2/profile/` and `SpaceEngineers2/state/` while the game is stopped. The first contains the world and the second contains the resume information and private server configuration. For an existing AMP installation using this port, restore those directories together and keep the same world name and scenario in AMP. The public template starts with directory listing disabled.

## Versions and credits

| Component | Version |
| --- | --- |
| Space Engineers 2 engine | 4.0.0.3169, supplied by the host |
| Y51 SE2 Online | [0.18.5 upstream commit](https://github.com/yellow5111/SE2Online/commit/8f2ccbe713f54ae894496ef34f2975dfa03a301f), patched during local build |
| Pulsar Linux x64 | v2.4.3 |
| CometWorks LinuxCompat2 | `f713880a05e1ffad2d6b489a6c1bc3c36103e030` |
| CometWorks Linux dependencies / native wrappers | v1.0.42 / v1.0.66 |
| Steamworks SDK Redist | SteamCMD application 1007, Linux x64 |

Y51 SE2 Online is provided courtesy of **yellow51 and Vyrex Interactive LLC**. The original license, including its free-distribution, non-commercial and attribution conditions, accompanies the patch. The game and its runtime belong to Keen Software House. Each host obtains its own copy. [Y51 license](LICENSE-Y51.txt)

Pulsar and LinuxCompat2 are fetched from their respective upstream projects. Their licenses and those of their dependencies apply to those components. [Pulsar](https://github.com/SpaceGT/Pulsar) · [LinuxCompat2](https://github.com/CometWorks/linux-compat2) · [Linux dependencies](https://github.com/CometWorks/linux-dependencies) · [Native wrappers](https://github.com/CometWorks/linux-native-wrappers)

For the AMP launcher and template checks, run `python3 -B -m unittest -v test_service` from this repository. Those tests exercise configuration, readiness reporting and save acknowledgements. A multiplayer smoke test requires the game files and a Steam connection.
