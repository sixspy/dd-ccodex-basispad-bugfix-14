window.MarksView = {
  props: ["rows", "mtm", "instruments", "board"],
  emits: ["refresh"],
  data() {
    return { form: { instrument_id: "", mark: "", index_price: "" }, err: "" };
  },
  computed: {
    anchorConflicts() {
      return (this.board || []).filter(
        (r) => r.consistent === false && r.status === "void"
      );
    },
  },
  methods: {
    async save() {
      this.err = "";
      try {
        await BasisAPI.upsertMark({
          instrument_id: Number(this.form.instrument_id),
          mark: Number(this.form.mark),
          index_price: Number(this.form.index_price),
        });
        this.$emit("refresh");
      } catch (e) { this.err = e.message; }
    }
  },
  template: `
  <div>
    <div class="panel">
      <h3>更新标记价</h3>
      <div class="form-grid">
        <div><label>标的</label>
          <select v-model="form.instrument_id"><option value="">选择</option>
            <option v-for="i in instruments" :value="i.id">{{ i.symbol }}</option></select></div>
        <div><label>标记价</label><input v-model="form.mark" /></div>
        <div><label>指数价</label><input v-model="form.index_price" /></div>
      </div>
      <div class="row"><button class="btn" @click="save">写入</button></div>
      <div class="err" v-if="err">{{ err }}</div>
    </div>
    <div class="panel" v-if="anchorConflicts.length">
      <h3>结算标记锚点告警 <span class="tag bad">{{ anchorConflicts.length }}</span></h3>
      <p class="meta">下列作废快照仍挂已结算台账，其结算标记价已失去锚点，盯市对账不得据此判平。</p>
      <table>
        <thead><tr><th>快照</th><th>标的</th><th>快照标记价</th><th>已结算台账</th><th>体检</th></tr></thead>
        <tbody>
          <tr v-for="r in anchorConflicts" :key="r.id">
            <td>{{ r.code }}</td><td>{{ r.instrument_id }}</td><td>{{ r.mark_price }}</td>
            <td>{{ r.ledger_settled }}</td>
            <td><span class="tag bad">{{ r.issue }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="panel">
      <h3>标记价</h3>
      <table>
        <thead><tr><th>标的</th><th>标记</th><th>指数</th><th>基差(bps)</th><th>状态</th></tr></thead>
        <tbody>
          <tr v-for="r in rows" :key="r.instrument_id">
            <td>{{ r.symbol || r.instrument_id }}</td><td>{{ r.mark }}</td><td>{{ r.index_price }}</td>
            <td>{{ r.basis_bps }}</td><td>{{ r.status }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="panel">
      <h3>盯市未实现</h3>
      <table>
        <thead><tr><th>簿</th><th>标的</th><th>仓位</th><th>均价</th><th>标记</th><th>UPNL</th></tr></thead>
        <tbody>
          <tr v-for="(r,i) in mtm" :key="i">
            <td>{{ r.sleeve_id }}</td><td>{{ r.instrument_id }}</td><td>{{ r.qty }}</td>
            <td>{{ r.avg_entry }}</td><td>{{ r.mark }}</td><td>{{ r.upnl }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`
};
