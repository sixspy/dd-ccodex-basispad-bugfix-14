window.DashboardView = {
  props: ["summary", "board"],
  template: `
  <div>
    <div class="panel">
      <div class="grid">
        <div class="kpi" v-for="k in cards" :key="k.label">
          <div class="label">{{ k.label }}</div>
          <div class="value">{{ k.value }}</div>
        </div>
      </div>
    </div>
    <div class="panel" v-if="conflicts.length">
      <h3>费率锚点冲突 <span class="tag bad">{{ conflicts.length }}</span></h3>
      <p class="meta">作废快照仍挂已结算台账，结算条目失去费率锚点；须在结算封批页处置，不得按已清刷绿。</p>
      <table>
        <thead><tr><th>快照</th><th>快照状态</th><th>已结算台账</th><th>体检</th></tr></thead>
        <tbody>
          <tr v-for="r in conflicts" :key="r.id">
            <td>{{ r.code }}</td><td>{{ r.status }}</td><td>{{ r.ledger_settled }}</td>
            <td><span class="tag bad">{{ r.issue }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="panel">
      <h3>产品骨架</h3>
      <p class="meta">量化纸面台按永续标的与策略簿下单撮合，资金费率与标记价同源入账，结算封批与强平队列互锁。</p>
    </div>
  </div>`,
  computed: {
    conflicts() { return (this.board || []).filter((r) => r.consistent === false); },
    cards() {
      const s = this.summary || {};
      return [
        { label: "活跃标的", value: s.instruments ?? "-" },
        { label: "活跃策略簿", value: s.active_sleeves ?? "-" },
        { label: "未完成委托", value: s.open_tickets ?? "-" },
        { label: "成交笔数", value: s.fills ?? "-" },
        { label: "强平排队", value: s.queued_liquidations ?? "-" },
        { label: "草稿费率", value: s.draft_funding ?? "-" },
        { label: "锁定结算", value: s.locked_settle_batches ?? "-" },
        { label: "官方结算", value: s.official_settle_batches ?? "-" },
        { label: "费率锚点冲突", value: this.conflicts.length },
        { label: "钱包余额合计", value: (s.wallet_balance_sum ?? 0).toFixed?.(2) ?? s.wallet_balance_sum },
        { label: "合计未实现盈亏", value: (s.aggregate_upnl ?? 0).toFixed?.(2) ?? s.aggregate_upnl },
      ];
    }
  }
};
