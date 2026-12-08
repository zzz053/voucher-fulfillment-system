Vue.component("activity-operations", {
  props: { api: { type: Function, required: true }, user: Object },
  data() {
    return { canManage: false, voucherId: "", orderId: "", report: null, tasks: [],
      busy: false, message: "", accountEpoch: 0 };
  },
  watch: {
    user: {
      immediate: true,
      async handler(user) {
        const epoch = ++this.accountEpoch;
        this.canManage = false;
        this.report = null;
        this.tasks = [];
        this.voucherId = "";
        this.orderId = "";
        this.message = "";
        this.busy = false;
        if (!user) return;
        try {
          const result = await this.api("/voucher/manage/capabilities", { quiet: true });
          if (epoch === this.accountEpoch) this.canManage = result.data?.can_create_voucher === true;
        } catch { if (epoch === this.accountEpoch) this.canManage = false; }
      },
    },
  },
  methods: {
    async inspect() {
      const epoch = this.accountEpoch;
      if (!/^\d+$/.test(this.voucherId)) { this.message = "请填写券 ID"; return; }
      this.busy = true;
      try {
        const [report, tasks] = await Promise.all([
          this.api("/ops/seckill/" + this.voucherId + "/reconcile"),
          this.api("/ops/seckill/tasks"),
        ]);
        if (epoch !== this.accountEpoch) return;
        this.report = report.data;
        this.tasks = (tasks.data || []).filter(row => String(row.voucher_id) === this.voucherId);
        this.message = "这是只读采样；处理中差异可能包含尚未登记的 Stream 预占。";
      } catch (error) { if (epoch === this.accountEpoch) this.message = error.message; }
      finally { if (epoch === this.accountEpoch) this.busy = false; }
    },
    async act(action) {
      const epoch = this.accountEpoch;
      if (!/^\d+$/.test(this.orderId)) { this.message = "请填写原订单 ID"; return; }
      const effect = action === "fail" ? "确认失败并尝试补偿原资格" : "按原订单号重新处理";
      if (!window.confirm(`对订单 ${this.orderId} ${effect}？请先核对订单与库存。`)) return;
      this.busy = true;
      try {
        await this.api(`/ops/seckill/requests/${this.orderId}/${action}`, { method: "POST" });
        if (epoch !== this.accountEpoch) return;
        this.message = "处理申请已接受；请重新查询任务、正式订单与库存确认最终结果。";
      } catch (error) { if (epoch === this.accountEpoch) this.message = error.message; }
      finally { if (epoch === this.accountEpoch) this.busy = false; }
    },
  },
  template: `<section v-if="canManage" class="panel experience-card ops-panel">
    <div class="ops-header">
      <div>
        <span class="eyebrow">管理员运营核对</span>
        <h2>活动核对与异常处理</h2>
        <p class="ops-desc">仅白名单管理员可操作。REVIEW 表示结果待核对，不能直接当作失败释放库存。</p>
      </div>
    </div>
    <div class="ops-row">
      <label class="ops-field"><span>券 ID</span><input class="ops-input" v-model.trim="voucherId" inputmode="numeric" placeholder="输入限量券 ID"></label>
      <button class="button primary" :disabled="busy" @click="inspect">查询对账与待处理请求</button>
    </div>
    <dl v-if="report" class="ops-report">
      <div><dt>初始库存 / 数据库剩余 / 正式订单</dt><dd>{{ report.initial_stock }} / {{ report.database_remaining }} / {{ report.persisted_orders }}</dd></div>
      <div><dt>Redis 剩余 / 未决预约 / 未解释差异</dt><dd>{{ report.redis_remaining }} / {{ report.unresolved_reservations }} / {{ report.redis_difference }}</dd></div>
      <div><dt>数据库库存守恒</dt><dd :class="report.database_consistent ? 'ops-ok' : 'ops-warn'">{{ report.database_consistent ? '成立' : '需要核对' }}</dd></div>
    </dl>
    <div class="table-scroll ops-table-wrap" v-if="tasks.length">
      <table class="ops-table">
        <thead><tr><th>原订单 ID</th><th>状态</th><th>原因（管理员）</th></tr></thead>
        <tbody><tr v-for="task in tasks" :key="task.order_id"><td><code>{{ task.order_id }}</code></td><td><span class="ops-badge">{{ task.state }}</span></td><td>{{ task.reason || '—' }}</td></tr></tbody>
      </table>
    </div>
    <div class="ops-row ops-actions-row">
      <label class="ops-field"><span>原订单 ID</span><input class="ops-input" v-model.trim="orderId" inputmode="numeric" placeholder="输入完整 Long 订单号"></label>
      <div class="ops-actions">
        <button class="button outline" :disabled="busy" @click="act('retry')">按原号重试</button>
        <button class="button ops-danger" :disabled="busy" @click="act('fail')">确认失败并补偿</button>
      </div>
    </div>
    <p v-if="message" role="status" class="ops-status">{{ message }}</p>
  </section>`,
});
