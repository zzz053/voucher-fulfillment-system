export const cacheLayers = [
  { key: "scope", name: "请求内缓存" },
  { key: "jvm", name: "Caffeine" },
  { key: "memcache", name: "Memcache" },
  { key: "redis", name: "Redis" },
  { key: "mysql", name: "MySQL" },
];

export function cacheSummary(samples) {
  const reads = samples.flatMap((sample) => sample.reads || []);
  const events = reads.flatMap((read) => read.events || []);
  return {
    requests: samples.length,
    reads: reads.length,
    scopeHits: events.filter(
      (event) => event.layer === "scope" && event.result === "hit",
    ).length,
    mysqlLoads: events.filter(
      (event) => event.layer === "mysql" && event.result === "load",
    ).length,
  };
}

export function readSource(read) {
  const source = (read.events || []).find(
    (event) => event.result === "hit" || event.result === "load",
  );
  return source
    ? cacheLayers.find((layer) => layer.key === source.layer)?.name ||
        source.layer
    : "未采样";
}

export function receiptsComplete(ids, rows, shopId) {
  if (!ids.length || new Set(ids).size !== ids.length) return false;
  return ids.every((id) =>
    rows.some(
      (row) =>
        row.eventId === id &&
        row.state === "PERSISTED" &&
        String(row.shopId) === String(shopId),
    ),
  );
}

export function receiptCount(ids, rows, shopId) {
  return new Set(
    rows
      .filter(
        (row) =>
          ids.includes(row.eventId) &&
          row.state === "PERSISTED" &&
          String(row.shopId) === String(shopId),
      )
      .map((row) => row.eventId),
  ).size;
}

export function sameOrder(first, second) {
  return first != null && second != null && String(first) === String(second);
}

export function orderStatus(order) {
  const amount = order?.pay_cents ?? order?.payValueSnapshot ?? order?.payValue;
  if (Number(order?.status) === 2 && amount != null && Number(amount) === 0) {
    return "领取成功";
  }
  if (Number(order?.status) === 2 && Number(order?.pay_type ?? order?.payType) === 0
      && (order?.pay_type != null || order?.payType != null)) {
    return "模拟支付完成";
  }
  return (
    {
      1: "待付款",
      2: "已领取 / 待核销",
      3: "已核销",
      4: "已取消",
      5: "退款中",
      6: "已退款",
    }[Number(order?.status)] || "状态待确认"
  );
}

export function activityHint(voucher) {
  return {
    UNSUPPORTED_PAID_SECKILL: "本轮仅支持免费限量活动",
    ACTIVITY_NOT_PUBLISHED: "活动尚未发布到执行入口",
    ACTIVITY_REQUIRES_RECOVERY: "活动需管理员核对后恢复",
    ACTIVITY_NOT_READY: "活动准备中或已暂停",
    ACTIVITY_NOT_STARTED: "活动尚未开始",
    ACTIVITY_ENDED: "活动已结束",
    SOLD_OUT: "入口库存已领完",
    EXECUTION_UNAVAILABLE: "入口状态暂不可确认，请稍后刷新",
    EXECUTION_DATA_INVALID: "入口数据待管理员核对",
  }[voucher?.unavailableReason] || "受理后请继续查询领取结果";
}
