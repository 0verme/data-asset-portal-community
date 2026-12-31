import assert from "node:assert/strict";
import test from "node:test";
import { getOperationLogDetail, getOperationLogList } from "./operationLogs.ts";
import { OPERATION_LOGS, OPERATION_RESULTS, type OperationLogItem } from "../data/operationLogs.ts";

test("audit Mock filters wall time and sorts exact identifiers before projecting one page", async () => {
  const logs: OperationLogItem[] = OPERATION_LOGS;
  const original = logs.slice();
  const item = (id: OperationLogItem["id"], createdAt: string, resultStatus = "success") => ({
    ...original[0]!, id, createdAt, resultStatus, requestParams: "x".repeat(2048),
  });
  const date = "2026-07-01";
  const minute = date + "T10:00";
  const high = "9007199254740993";
  const low = "9007199254740992";
  try {
    logs.splice(0, logs.length,
      item(low, minute + ":00.000Z"), item(0, date + " 00:00:00"),
      item(high, date + " 10:00:00"), item(9, minute + ":59.999999", "failure"),
      item(10, date + " 10:00:59.999999"), item(1, date + "T10:01:00"),
    );
    const filter = { startTime: minute, endTime: minute + ":59.999999", pageSize: 2, summary: true };
    const first = await getOperationLogList(filter);
    assert.equal(first.total, 4);
    assert.deepEqual(first.items.map(row => row.id), [10, 9]);
    assert.deepEqual(Object.keys(first.items[0]!).sort(), [
      "costTimeMs", "createdAt", "deptName", "id", "ipAddress", "moduleName", "operationDesc",
      "operationObject", "operationType", "resultStatus", "userName",
    ]);
    const second = await getOperationLogList({ ...filter, page: 2 });
    assert.deepEqual(second.items.map(row => row.id), [high, low]);
    const last = await getOperationLogList({ ...filter, page: 3 });
    assert.equal(last.total, 4);
    assert.deepEqual(last.items, []);
    assert.deepEqual((await getOperationLogList({ endTime: date })).items.map(row => row.id), [0]);
    const full = await getOperationLogList({ startTime: date, endTime: minute });
    assert.deepEqual(full.items.map(row => row.id), [high, low, 0]);
    assert.equal(full.items[0]!.requestParams.length, 2048);
    assert.deepEqual(await getOperationLogDetail(high), full.items[0]);
    assert.equal((await getOperationLogDetail(0)).id, 0);
    assert.deepEqual(OPERATION_RESULTS.map(option => option.value), ["success", "failure"]);
    assert.deepEqual((await getOperationLogList({ result: "failure" })).items.map(row => row.id), [9]);
  } finally {
    logs.splice(0, logs.length, ...original);
  }
});
