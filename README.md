# BOINC for Home Assistant

Monitor and control a [BOINC](https://boinc.berkeley.edu) client from Home Assistant.

BOINC is the software behind volunteer computing projects such as Einstein@Home, Rosetta@home and World Community Grid: it downloads scientific tasks from the projects you join and computes them on your computer. This integration talks to the BOINC client directly over your local network, using the GUI RPC protocol that the BOINC Manager also uses.

Use it to see whether your computer is computing tasks for science, for example to check that BOINC resumes after you stopped using the computer, or to get notified when it has had no task running for a long time. You can also suspend and resume computing, for example to compute only when electricity is cheap or your solar panels produce more than you use.

To run BOINC on the Home Assistant host itself, see the [BOINC apps](https://github.com/hectorespert/boinc-addons).

## Prerequisites

1. Make sure a BOINC client is running on a computer that Home Assistant can reach on your network.
2. Allow the BOINC client to accept GUI RPC connections from Home Assistant. By default, BOINC only accepts connections from the computer it runs on. Do one of the following:
   - Add the IP address or hostname of the computer that runs Home Assistant to the `remote_hosts.cfg` file in the BOINC data directory, one per line.
   - Allow connections from any computer by adding `<allow_remote_gui_rpc>1</allow_remote_gui_rpc>` to the `<options>` section of the `cc_config.xml` file in the BOINC data directory.
3. Restart the BOINC client.
4. Find the GUI RPC password of the BOINC client. It is the content of the `gui_rpc_auth.cfg` file in the BOINC data directory. The BOINC data directory is, for example:
   - Windows: `C:\ProgramData\BOINC`
   - macOS: `/Library/Application Support/BOINC Data`
   - Debian and Ubuntu: `/var/lib/boinc-client`
5. If a firewall is between Home Assistant and the BOINC client, allow TCP connections to the GUI RPC port of the BOINC client. The default port is `31416`.

## Installation

Requires Home Assistant 2026.10 or newer.

### Marketplace

[![Open your Home Assistant instance and open a repository inside the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=hectorespert&repository=ha-boinc&category=integration)

Or add `https://github.com/hectorespert/ha-boinc` to the Marketplace as a custom repository of the **Integration** type. Install **BOINC** and restart Home Assistant.

### Manual

Download `boinc.zip` from the [latest release](https://github.com/hectorespert/ha-boinc/releases/latest), extract it into a `custom_components/boinc` folder in your Home Assistant configuration, and restart Home Assistant.

## Configuration

### BOINC app

If you run BOINC with the [BOINC app](https://github.com/hectorespert/boinc-addons) on the Home Assistant host, the app announces its BOINC client to Home Assistant. This needs version 3.15.0 or later of the app. Go to **Settings** > **Devices & services**, find **BOINC** under **Discovered**, and select **Add**. You don't need to enter the host, port or password.

When you change the GUI RPC password in the app, Home Assistant takes the new password the next time the app starts.

If you set the GUI RPC password of the app to an empty string, the app doesn't announce its BOINC client.

### Other computers

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=boinc)

Or go to **Settings** > **Devices & services**, select **Add integration** and search for **BOINC**.

| Field | Description |
| --- | --- |
| Host | The hostname or IP address of the computer that runs the BOINC client. |
| Port | The port the BOINC client listens on for GUI RPC connections. The default is `31416`. |
| Password | The GUI RPC password, from the `gui_rpc_auth.cfg` file in the BOINC data directory. |

### Changing the host, port or password

If the computer gets a new IP address, or you change the port or password of the BOINC client, go to **Settings** > **Devices & services**, select **BOINC**, open the menu of the entry and select **Reconfigure**. Leave the password empty to keep the current one. The entities keep their names and history.

The new address must reach the same computer: if another BOINC client answers there, the reconfiguration is aborted. To monitor another computer, add a new entry instead.

You don't need to reconfigure the BOINC client of the BOINC app: the app sends its host, port and password to Home Assistant every time it starts.

## Supported functionality

The integration creates a device for each BOINC client, named after the computer it runs on. The device page shows the version of the BOINC client as its firmware, and the CPU of the computer as its hardware. Upgrading BOINC restarts the BOINC client, and the integration reads the version and the CPU again when it connects to it again, so the device shows the new version within a minute.

The device has the following entities.

### Sensors

- **Running tasks**: the number of tasks the BOINC client is computing right now. Tasks that are waiting to start, paused, or finished are not counted. When BOINC is suspended, for example because you are using the computer or because you set it to never compute, the value is `0`.

- **Waiting tasks**: the number of downloaded tasks that are waiting to run, as the BOINC Manager shows them with **Waiting to run** or **Ready to start**. Tasks that are running, suspended, still downloading, or finished are not counted. When BOINC is suspended, the waiting tasks count as suspended, so the value is `0`.

- **Suspended tasks**: the number of downloaded tasks that are not running because BOINC is suspended, because you suspended the task or its project in the BOINC Manager, or because the task uses a GPU and GPU computing is suspended. A running task is never counted, even if it uses a GPU and GPU computing was just suspended.

- **Tasks ready to report**: the number of finished tasks whose results are uploaded and that the BOINC client has yet to report to their project, as the BOINC Manager shows them with **Ready to report**. BOINC reports them the next time it contacts the project. Tasks that ended in an error or were aborted are not counted.

- **Tasks with computation errors**: the number of tasks that failed while BOINC computed them, as the BOINC Manager shows them with **Computation error**. BOINC reports them to their project like finished tasks, and removes them once the project acknowledges them. Tasks that failed to download or upload, or were aborted, are not counted.

- **Aborted tasks**: the number of tasks that were aborted before they finished, as the BOINC Manager shows them with **Aborted**. You or the project can abort a task, and the BOINC client aborts one that didn't start before its deadline or exceeded its run time, memory or disk limit. BOINC reports them to their project like finished tasks, and removes them once the project acknowledges them.

- **Suspend reason**: why the BOINC client suspended computing, as the BOINC Manager shows it after **Computing suspended**, or **Not suspended**. For example **User request** when you turned off the **Computing** switch, **Computer is in use** or **Time of day** when your BOINC computing preferences pause it, or **CPU is busy** when other programs use the CPU. If you limit the CPU time BOINC uses, BOINC pauses many times a second to stay under the limit, and these pauses don't count. The sensor is in the **Diagnostic** section of the device page.

- **GPU suspend reason**: why the BOINC client suspended the tasks that use a GPU. It is the reason of **Suspend reason** if computing is suspended, and otherwise **User request** when you turned off the **GPU computing** switch, **Computer is in use** when your preferences don't allow using the GPU while you use the computer, or **An exclusive app is running**. The sensor only exists if the BOINC client found a GPU, and is in the **Diagnostic** section of the device page.

- **Network suspend reason**: why the BOINC client suspended its network activity, or **Not suspended**. For example **User request** when you turned off the **Network** switch, **Time of day** when your BOINC network preferences only allow some hours, or **Network transfer limit exceeded** when it reached the transfer limit of your preferences. The sensor is in the **Diagnostic** section of the device page.

- **Computing mode**, **GPU computing mode** and **Network mode**: the modes of the **Activity** menu of the BOINC Manager, **Always**, **Based on preferences** or **Suspended**. The switches are on for both **Always** and **Based on preferences**: these sensors tell them apart. With **Always**, BOINC ignores your preferences, and computes even while you use the computer. If someone set a mode for a while in the BOINC Manager, they show that mode until it ends. The GPU computing mode only exists if the BOINC client found a GPU. The sensors are in the **Diagnostic** section of the device page.

- **Network status**: whether the BOINC client uses the network. **Communicating** when it transferred something in the last 10 seconds, **Doesn't need a connection** when it has nothing to transfer, **Needs a connection** when it has something to transfer but couldn't connect, and **Checking the connection** while it checks whether the internet is reachable after a failure. As the integration polls every 60 seconds, it often goes between **Communicating** and **Doesn't need a connection**: look for **Needs a connection**, which means BOINC can't reach its projects. The sensor is in the **Diagnostic** section of the device page, and is disabled by default, as its changes every minute would fill the history. To use it, open it from the device page, select the settings icon, turn on **Enabled** and select **Update**. If the sensor already existed before it became disabled by default, it keeps its setting.

### Binary sensors

- **Suspended**: on when the BOINC client suspended computing, for any of the reasons that **Suspend reason** shows. When the **Computing** switch is on but this sensor is on too, your BOINC computing preferences pause it. When it is off but **Running tasks** is `0`, the BOINC client has no task to compute.

- **GPU suspended**: on when the BOINC client suspended the tasks that use a GPU, also because computing is suspended. The sensor only exists if the BOINC client found a GPU.

### Switches

- **Computing**: whether the BOINC client may compute, as set in the **Activity** menu of the BOINC Manager. It is off when the BOINC client is set to **Suspend**, and on when it is set to **Run always** or **Run based on preferences**. Turning it off suspends computing, and turning it on sets the BOINC client to **Run based on preferences**, so your BOINC computing preferences, such as not computing while you use the computer, still apply. The switch stays on when BOINC pauses because of those preferences: use the **Suspended** binary sensor to see whether BOINC is paused, and **Suspend reason** to see why.

  Suspending computing pauses the tasks right away. Work done since a task last saved its progress, at its last checkpoint, is computed again when it resumes. The BOINC client keeps running, downloading and uploading tasks.

  For example, to compute only during the off-peak period of your electricity tariff:

  ```yaml
  triggers:
    - trigger: state
      entity_id: sensor.electricity_period
  actions:
    - action: "switch.turn_{{ 'on' if trigger.to_state.state == 'P3' else 'off' }}"
      target:
        entity_id: switch.cruncher_computing
  ```

- **GPU computing**: whether the BOINC client may use the GPU, as set in the **Activity** menu of the BOINC Manager. It works like **Computing**, but only for the tasks that use a GPU: turning it off suspends them, and tasks that only use the CPU keep running. Turning off **Computing** suspends the GPU tasks too, whatever this switch says. The switch only exists if the BOINC client found a GPU on the computer. BOINC looks for GPUs when it starts: if you add a GPU later, restart the BOINC client, and the GPU switch and sensors appear within a minute, as the integration reloads by itself. If BOINC no longer finds the GPU, they become unavailable, and come back with their history once BOINC finds it again.

- **Network**: whether the BOINC client may use the network, as set in the **Activity** menu of the BOINC Manager under network activity. Turning it off suspends the network activity: BOINC stops downloading and uploading files, and doesn't contact its projects to report finished tasks or get new ones. The tasks it already downloaded keep computing, and their results wait to be uploaded. Turning it on sets the network activity to **based on preferences**, so your BOINC network preferences still apply. Use it, for example, to keep BOINC off a metered connection.

### Update

- **BOINC client**: on when a newer version of the BOINC client is available, as **Check for new BOINC version** in the **Help** menu of the BOINC Manager tells. Home Assistant then lists it under **Settings** > **Updates**, with a link to the download page of the BOINC website. The integration can't install it: download and install it on the computer, and the entity turns off within a minute of the BOINC client starting again. The entity is in the **Diagnostic** section of the device page.

  The integration checks once a day, and when Home Assistant starts. To check now, select **Check for updates** in **Settings** > **Updates**. To check, the BOINC client asks the BOINC website, even while its network activity is suspended, so the integration doesn't check while it is: the entity keeps what the last check found, and is unknown until the first one. When a newer version is available, the BOINC client posts its notice about it again after each check, so it shows as a new notice in the BOINC Manager.

## Data updates

The integration polls the BOINC client every 60 seconds. It keeps the connection open between updates and connects again if the BOINC client restarts. Then it reads the version of the BOINC client and the hardware of the computer again, as an upgrade or a new GPU needs a restart of BOINC.

Once a day it checks for a newer version of the BOINC client, on a connection of its own, as the BOINC client answers only once the BOINC website has. The updates every 60 seconds go on meanwhile.

## Known limitations

- The integration needs a GUI RPC password. If the `gui_rpc_auth.cfg` file of your BOINC client is empty, write a password in it and restart the BOINC client.
- The integration only discovers the BOINC client of the BOINC app. You need to add BOINC clients on other computers manually.
- BOINC only accepts connections over IPv4, so you can't use an IPv6 address as the host.

## Troubleshooting

### "Failed to connect" during setup

Home Assistant didn't get an answer from a BOINC client at the host and port you entered.

1. Make sure the BOINC client is running.
2. Make sure the BOINC client accepts connections from the computer that runs Home Assistant, as described in the [prerequisites](#prerequisites). Restart the BOINC client after changing `remote_hosts.cfg` or `cc_config.xml`.
3. Make sure no firewall blocks the GUI RPC port, `31416` by default, between Home Assistant and the computer that runs the BOINC client.
4. Check the host and port.

### "Invalid authentication" during setup

The BOINC client rejected the password. Copy the password again from the `gui_rpc_auth.cfg` file in the BOINC data directory. The file only contains the password.

### "Authentication failed" after changing the password

If the BOINC client rejects the password, for example because you changed the content of `gui_rpc_auth.cfg`, the entities become unavailable and **Settings** > **Devices & services** asks you to re-authenticate the BOINC entry. This happens at the next update, within a minute, or right away when you turn a switch. Start the re-authentication there and enter the new password from the `gui_rpc_auth.cfg` file. The integration then reloads with the new password.

### Downloading diagnostics

When you report a problem, attach the diagnostics of the entry: go to **Settings** > **Devices & services**, select **BOINC**, open the menu of the entry and select **Download diagnostics**. They contain the version of the BOINC client, the CPU and GPUs of the computer, the run, GPU and network modes of the BOINC client, whether and why it is suspended, the status of its network, and the newer version of BOINC the last check found. They don't contain the address, password, name or identifier of the computer, nor your tasks or projects.

## Removing the integration

Go to **Settings** > **Devices & services**, select **BOINC**, open the menu of the entry and select **Delete**. No extra steps are required.

## Development

```bash
python3.14 -m venv .venv
.venv/bin/pip install --group typing --group lint
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
```

## License

[Apache License 2.0](LICENSE). The BOINC logo belongs to the [BOINC project](https://github.com/BOINC/boinc).
