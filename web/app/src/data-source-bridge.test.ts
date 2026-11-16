import assert from "node:assert/strict";
import test from "node:test";
import {
  brokerAccountRows, DataSourceBridge, dataSourceTransport, sourceCredentialPayload,
  type SourceSnapshot,
} from "./data-source-bridge.ts";

test("an external device connector receives only the configured account fields", async () => {
  const preset = {
    id: "external-example", name: "External example",
    credential_fields: [{id: "token", label: "Token"}],
  };
  const sent: Record<string, unknown>[] = [];
  const transport = dataSourceTransport({tradeResearchClient: {dataSources: {
    async request(message: Record<string, unknown>) {
      sent.push(message);
      return {success: true};
    },
  }}})!;
  const credentials = sourceCredentialPayload(preset, ["paper"], {
    paper: {token: "fixture-token", unrelated: "ignored"},
    live: {token: "ignored"},
  });
  await new DataSourceBridge(transport).request("save", {
    provider: preset.id, modes: ["paper"], credentials,
  });
  assert.deepEqual(sent, [{
    action: "save", provider: "external-example", modes: ["paper"],
    credentials: {paper: {token: "fixture-token"}},
  }]);
});

test("accounts retain their installation and are selected by mode across sources", () => {
  const account = {attached: true, connection: "reachable", accountMask: "", quotePermissions: []};
  const snapshot: SourceSnapshot = {
    runtime_available: true, import_modes: [], deviceID: "device",
    connections: [
      {id: "a", provider: "tiger", name: "Tiger", accounts: [
        {...account, id: "a.paper", mode: "paper"},
        {...account, id: "a.live", mode: "live"},
      ]},
      {id: "b", provider: "external-example", name: "Other", accounts: [
        {...account, id: "b.live", mode: "live"},
      ]},
    ],
    bundle_installations: [
      {bundle_id: "OtherBundle", bundle_version: "1", bundle_fingerprint: "fixture",
        installation_id: "device.other.live", owner: "device", device_id: "device",
        source_id: "b", account_id: "b.live", account_mode: "live",
        execution_location: "client", registered_node: false, members: []},
    ],
  };
  assert.deepEqual(brokerAccountRows(snapshot, "paper").map(row => row.id), ["a.paper"]);
  assert.deepEqual(brokerAccountRows(snapshot, "live").map(row => [row.id, row.bundle?.installation_id]),
    [["a.live", undefined], ["b.live", "device.other.live"]]);
});
