# Lab services

Argo CD tracks the GitHub dev branch. The root chart includes seven additional child Applications. The existing Monitoring Application also scrapes kubelet, cAdvisor and Node Exporter. Check the [dashboard inventory](dashboards.json) for the exact tile links, Prometheus queries and monitor thresholds. The inventory documents the settings in the Homarr and Kuma databases. Recreating those volumes requires restoring their contents or reapplying the settings through the apps.

| Component | Where to look | Operating details |
| --- | --- | --- |
| [Hubble](../../apps/hubble/) | [Network flows](https://hubble.lab.home.arpa/) | Uses Cilium peers and the cluster CA. The bootstrap job creates the relay client certificate and a CronJob renews it. |
| [Monitoring](templates/monitoring.yaml) | [Prometheus targets](https://prometheus.lab.home.arpa/targets) | Expect two kubelet endpoints per node and one Node Exporter per node. |
| [ntfy](../../apps/ntfy/) | [Lab alerts](https://ntfy.lab.home.arpa/talos-lab) | Sign in and subscribe to talos-lab. Kuma publishes over the internal service with a topic-specific write-only token. Anonymous access is denied. |
| [Renovate](../../apps/renovate/) | [Argo CD](https://argocd.lab.home.arpa/applications/argocd/renovate) | Runs daily at 04:17 UTC. It checks dev in read-only mode without a token. With a repository token it opens PRs against dev. Automatic merging is off. |
| [Smallstep](../../apps/smallstep/) | [Argo CD](https://argocd.lab.home.arpa/applications/argocd/smallstep) | The CA serves the cluster internally. cert-manager requests a 30-day certificate for Caddy and schedules replacement 10 days before expiry. |
| [KRR](../../apps/krr/) | [Sizing report](https://krr.lab.home.arpa/) | Refreshes every six hours using up to 72 hours of metrics. It reports recommendations only. Readiness fails for data older than nine hours. |
| [ChangeDetection.io](../../apps/changedetection/) | [Page watches](https://changes.lab.home.arpa/) | Uses HTTP fetching. Network policy permits DNS and web access to public IPv4 destinations. |
| [BentoPDF](../../apps/bentopdf/) | [PDF tools](https://pdf.lab.home.arpa/) | Processes documents in the browser. No document volume is mounted. |

The two periodic scans run on talos-worker-1, the larger worker. If it is unavailable the scans wait for it.

## DNS and TLS

Install the [Unbound include](../../apps/smallstep/opnsense/talos-lab-apps.conf) on OPNsense in /usr/local/etc/unbound.opnsense.d. Validate the generated configuration in /var/unbound before reloading. This router file is outside Argo CD. Use the VPN resolver for lab.home.arpa. The existing sslip.io hostnames remain available.

Only distribute the public root after verifying its fingerprint. Keep its encrypted signing key and recovery password offline. The online intermediate is name constrained and its policy is recorded in [authority-policy.json](../../apps/smallstep/authority-policy.json). Keep the live private CA configuration, policy, SAN list, DNS records and Caddy allowlist in sync when adding names. Rancher on its original hostname, Dex and Omni retain their own certificates.

The [issuer controller](../../apps/smallstep/templates/controller.yaml) and CRDs are based on Smallstep step-issuer chart 1.12.1. The controller uses a mounted provisioner password, with no cluster-wide Secret read permission. Back up the issuer database and private material separately. A new root requires updating the issuer bundle and client trust.

## Credentials outside Git

| Namespace and Secret | Required content |
| --- | --- |
| edge/lab-web-auth | bcrypt hash in hash for the Hubble, KRR and ChangeDetection.io sign-in at Caddy |
| edge/step-ca-issuer | ca.json, root_ca.crt, issuer.crt, encrypted issuer.key and password for the intermediate |
| edge/step-issuer-provisioner | password for the lab-ingress JWK |
| lab/ntfy-auth | NTFY_AUTH_USERS and NTFY_AUTH_TOKENS, including the private Kuma publishing token |
| lab/renovate-github | Optional token key with GitHub access limited to this repository. Rotate before expiry. |

cert-manager maintains edge/lab-ingress. Caddy reads this chain for shared routes and falls back to its bootstrap certificate if the Secret is absent. Ensure both Caddy replicas have refreshed after any change. Keep the original ntfy token and Kuma notification settings together when rotating credentials.
