# Use Magpie Console

English · [简体中文](user-guide.zh-CN.md) · [Install](deployment.md) · [Screenshots](screenshots.md)

## Sign in

Open [localhost](http://localhost:18425/magpie-console/) on the host or through the SSH tunnel. If you configured HTTPS, open `/magpie-console/` on that site. Select **English** from the globe menu. First-time administrators use `madmin` and the password set during installation. Enter a six-digit code only if prompted.

For a lost or legacy built-in password, ask the host operator to [reset madmin](deployment.md#reset-the-built-in-password). This keeps two-factor authentication in place.

| Role | Where to start |
| --- | --- |
| User | **My usage** shows your keys and usage. Manage sessions and two-factor authentication in **Sign-in security**. |
| Group administrator | **My groups** shows subscription capacity and reset times. Create a personal key locked to one managed group. |
| Administrator | Check the selected node before editing subscriptions, permissions or limits. |

## Give a teammate a key

1. Open **Subscriptions**. Confirm the account and remaining capacity. If needed, add a subscription and complete authorization with the provider. For an API upstream use **Providers & models**.
2. In **Groups & routing**, create an account group and choose the subscriptions your teammate may use.
3. In **Users**, create the user. In **Subscription access**, select that group, preview changes and save. Web sign-in is optional and configured separately.
4. In **Gateway keys**, choose **New key** and verify the owner. **Ownership is permanent.** Copy the full value into a password manager before closing the dialog. Rotation invalidates the old value.
5. Configure the client with the Magpie inference URL, an allowed model and this key. Keep the gateway management key on the server. After a normal request, filter **Request logs** by user and key.

## Manage day-to-day use

| Goal | Action |
| --- | --- |
| Limit a user | Set **Users → Quota** for a rolling 5 hours, 24 hours or 7 days. Two keys with 60 and 40 calls count as 100 on that node. Synchronization runs periodically and may overshoot. Use **Gateway keys** for native per-key limits. |
| Check a reset | **Subscriptions** shows provider windows. **Use reset** consumes a real allowance and cannot be undone. Resetting a key's counter is a separate action. |
| Trace a failure | Check **Live monitor**, filter **Request logs**, then look in **Audit log** for access changes. **Cost analysis** shows estimates and exports CSV. |
| Protect access | Enable two-factor authentication under **Sign-in security**. Keep setup material private. Revoke old sessions. |
| Connect another node | Install a console on each node. In **System → System settings → Nodes**, add its full HTTPS console URL and peer token. Protect the token like an administrator password. |
| Send notifications | Configure a trusted robot in **System → Notifications → Feishu reports**, preview the report and check recipients before enabling details. Detailed alerts may include full email addresses. **Alerts** has a separate delivery switch. |

For a missing key, check the selected node, ownership, group scope and quota status. Never paste a key, authorization redirect, session cookie or policy backup into an issue.

[Advanced reference in Chinese](reference.zh-CN.md) · [Language packs](language-packs.md) · [Security](../SECURITY.md)

### Native key limits in v0.14.0

In **Gateway keys → Limits**, use USD 0.0001 increments. A blank or zero cost requires a positive token cap. If a submitted change cannot be verified, refresh and check the selected node before trying again. User and pool quotas keep their existing precision.

Check the models, subscription window and stop percentage shown for advanced limits. Edit these rules in Magpie. For a native **key group**, Magpie shares settings across keys even if they belong to different Console users. Manage the shared settings in Magpie. Resetting an individual usage counter remains available. If account access drifts, the console attempts to pause that key. Check the group and user grants before ungrouping the key in Magpie and retrying synchronization. An account group used for subscriptions is a separate setting.

## Edit model routing groups in v0.18.0

As an administrator, select a node and open **Groups & routing → Model routing groups**. Regular members participate in normal routing. Rule-only members need a matching rule. Disabled members stay in the group. Manual routing uses the selected member. Rule targets include first choices, fallbacks and pause rules.

Choose **Edit**. Keep locked members and at least one member available for regular routing. New models go last. Groups with protected members cannot be deleted here. Use Magpie for dynamic, manual, nested, account-bound and key-bound groups or other advanced settings. Incompatible nodes show read-only routing groups. Account groups remain separate.

On conflict, refresh and compare changes. After a timeout or an unverified submission, check the node before trying again. Avoid concurrent edits in Magpie and Console. Review the gateway notices in **Updates**. Installing Console alone leaves the gateway unchanged.

## Single sign-on in v0.17.0

[Set up HTTPS and optional dependencies](deployment.md#oidc-setup) · [View the configuration form](screenshots/oidc.png)

1. Sign in with a local administrator password. Open **System → System settings → Sign-in security → Configure OIDC**. This manages the sign-in node regardless of the node selector. Keep madmin available for emergency access.
2. Register the exact Redirect URI including its final slash. Enter the issuer, client ID, optional button label and space-separated scopes including openid. Public clients leave the secret blank. Confidential clients use client_secret_basic. A blank field retains an existing secret unless you select Clear.
3. **Test connection** checks dependencies, HTTPS discovery, certificate trust, issuer, endpoint URLs, advertised capabilities and signing keys. It sends no password or client secret. Save with SSO disabled, then open **User bindings**. Search by name, ID, email or subject. Edit a regular user with sign-in access and enter the exact sub.
4. Enable SSO and confirm with your administrator password. Verify credentials, callback, role, two-factor authentication and audit events by signing in from a separate browser session. Saving configuration ends all SSO sessions. Editing a binding ends the user's sessions.
5. Matching and registration are opt-in. Include email in scopes. A signed ID token must contain a verified email. Matching uses the address explicitly entered for a regular user. Administrators and group administrators require manual binding. Registration requires an allowed domain or organization and creates a regular account without a password, keys or additional grants. Domain restrictions apply to exact domains. Organization IDs match a string claim exactly. All configured restrictions apply to every SSO login.
6. Verify sign-in before disabling passwords. Unlinking blocks automatic relinking and preserves the password setting. To recover access, set a strong password in Users and turn password sign-in back on in User bindings. Password confirmation for security changes is unavailable while password sign-in is disabled.

Web settings override environment settings. Changing issuer or client ID requires confirmation to clear bindings and registered emails. Replace or explicitly clear any previous secret.

## Notifications and system settings in v0.16.0

[View report history](screenshots/report-history.png)

Administrators can switch between Alerts and Feishu reports under **System → Notifications**. **System settings** groups nodes, fleet management, sign-in security and backups. Security stays local to the signed-in console. Other roles still have a separate security entry.

1. Select a node and open **Feishu reports → Report settings**. Existing bots keep 22:00 Beijing time. New ones default to 22:05. Preview sends nothing. Confirming a test sends a short message without usage data to the saved bot.
2. **Report history** summarizes 30 days. Filter by date or outcome, inspect attempts and download a saved snapshot as HTML or JSON. Protect these files as usage records. Older nodes need an upgrade. Legacy entries have no snapshots.
3. Retention defaults to 90 days. Reducing it deletes older history. Disabling snapshots prevents automatic retries and resends for new reports. Saving settings cancels pending retries.
4. Rate limits, DNS failures and refused connections allow retries after 1, 3 and 10 minutes. For an uncertain result check the group before confirming a resend. Changing or deleting the bot invalidates old resends. Revoking details invalidates detailed resends. Pausing the schedule still allows confirmed manual sends.
5. After a statistics failure, regeneration is available for 30 minutes and covers the 24 hours up to the new attempt. Check the overview and the report delivery filter in Alerts for issues. These events stay in the console.

## Personal limits and node updates in v0.15.0

In **My usage**, check caps, reset times and subscription stop percentages. A model restriction applies to selected requests. Personal limits omit subscription accounts and model lists. A stop percentage alone has no progress bar. Ask an administrator about unknown periods or missing counters.

As an administrator, select a node and open **Updates**. Review the listed fixes. Only **Check for updates** queries the official stable release. Verify the reported version against the running gateway. It can come from a saved status or environment setting. Unknown and preview builds get no suggested target. Use deployment tools for externally managed nodes. Checking never installs an update.

Plan client changes before rotating a key. Starting with [Magpie v0.1.7892](https://github.com/yetone/magpie-releases/releases/tag/v0.1.7892), rotation revokes temporary keys issued with the old value and disconnects its live routing and usage streams. Check and revoke temporary keys manually on older or unknown builds. Also review keys from rotations before the fix.

## About and sponsorship

After signing in, choose **About the project** at the end of the menu for the local version, maintainer, license, upstream project and issue tracker. On mobile, swipe along the menu. **Support the project** offers Patreon (from v0.13.2), Afdian and personal WeChat Pay and Alipay codes. Select a code to enlarge it and verify the recipient before paying. Sponsorship is optional.

Administrators can clear **Show sponsorship links to everyone on this console** under **About the project** and save. Check the box again to restore the links. The setting applies to the console you signed in to, regardless of the selected node. Refresh other open tabs to see the change. The repository README is unaffected.
