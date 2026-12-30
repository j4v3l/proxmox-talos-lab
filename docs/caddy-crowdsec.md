# Caddy and CrowdSec

The `caddy` and `crowdsec` Argo CD Applications follow GitHub `dev`. Both run in `edge`. Caddy owns the existing MetalLB ingress address with local traffic policy. The two Caddy pods run on different workers. The Caddy image pins a build of Caddy 2.11.9 with the native CrowdSec HTTP bouncer. Check both the [build](https://github.com/serfriz/caddy-custom-builds/tree/main/caddy-crowdsec) and [bouncer](https://github.com/hslatman/caddy-crowdsec-bouncer) before changing the digest.

## Dashboard and checks

Sign into [CrowdSec Console](https://app.crowdsec.net/) and select **talos-lab**. The single engine stores enrollment, local configuration and its SQLite database on a two-replica Longhorn claim. The hosted service receives security signals. Raw access logs are read locally using namespaced pod log access. Console counters may take time to update.

```sh
export KUBECONFIG="$PWD/_out/kubeconfig"
kubectl -n edge get pods,svc,pvc
kubectl -n edge exec deploy/crowdsec -- cscli console status
kubectl -n edge exec deploy/crowdsec -- cscli bouncers list
kubectl -n edge exec deploy/crowdsec -- cscli metrics show acquisition
kubectl -n edge exec deploy/crowdsec -- cscli alerts list
kubectl -n edge exec deploy/crowdsec -- cscli decisions list
```

Caddy polls the internal Local API every 10 seconds. The API accepts connections only from Caddy pods. Check recent pulls for both active pod addresses. Older entries can remain visible after a rollout. The [allowlist](../gitops/apps/crowdsec/templates/acquisition.yaml) excludes the VPN administrator, loopback, cluster nodes, pods and services from local detections. Other private clients are eligible for automatic bans. Verify VPN address assignment before changing exemptions. Keep administrative access to Kubernetes separate from the ingress.

## Route lifecycle

- Set `ingressClassName: caddy` on each Ingress. The route helper supports a single `/` Prefix or ImplementationSpecific path per host and same-namespace Services. Add the Ingress name, allowed hostname prefix, and any named port mapping or TLS Secret to [Caddy values](../gitops/apps/caddy/values.yaml). Use `h2c` for the Omni and SideroLink gRPC backends.
- The helper reads only named objects. It checks every 45 seconds and reloads through loopback. Existing Rancher, Dex and Omni certificates stay in their own namespaces. Certificate files for the proxy live in pod memory. Other HTTPS routes have a self-signed fallback certificate. It requires separate trust. HTTP remains available on routes that previously allowed it.
- The controller preserves the last working configuration on a validation or API error. Check `kubectl -n edge logs caddy-0 -c routes --tail=5`. Verify successful reconciliation on both pods before retiring a certificate or removing a route.
- Keep `edge/caddy-bouncers` outside Git. The initial installation requires two independent random keys named `caddy-0` and `caddy-1` supplied before Argo CD starts the pods. For rotation, coordinate the corresponding registered bouncers with the Secret and roll one proxy at a time. Updating the Secret alone does not replace a key already registered in the database.
- On a fresh cluster, provision the namespace and Secret before syncing the root. Run `kubectl -n edge exec deploy/crowdsec -- cscli console enroll --quick --name talos-lab --disable context` only for an unenrolled engine. Complete the private link in the intended account, restart the engine and verify its Console status. Never commit enrollment URLs, API keys or TLS keys.
