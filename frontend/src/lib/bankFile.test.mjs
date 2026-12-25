import assert from "node:assert/strict";
import test from "node:test";

import { reasonsLeftOut } from "./bankFile.js";

const paid = { total_payable: 100, bank_account_no: "1", bank_ifsc: "X", payment_mode: "Bank Transfer" };

test("only a complete, positive, unheld bank payee is in the transfer file", () => {
  assert.deepEqual(reasonsLeftOut(paid, false), []);
  const out = [{ calc_error: "x" }, { payment_mode: "Cash" }, { total_payable: 0 }, { total_payable: -1 },
    { bank_ifsc: "" }, { pay_checks: [{ key: "bank_details", detail: "bad" }] }, { salary_hold: true }];
  for (const change of out) assert.ok(reasonsLeftOut({ ...paid, ...change }, false).length, JSON.stringify(change));
});
