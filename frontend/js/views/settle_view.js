window.SettleView = {
  props: ["batches", "board"],
  emits: ["refresh"],
  data() { return { title: "日终结算", err: "" }; },
  computed: {
    conflicts() { return (this.board || []).filter((r) => r.consistent === false); },
  },
  methods: {
    async create() {
      this.err = "";
      try { await BasisAPI.createBatch({ title: this.title }); this.$emit("refresh"); } catch (e) { this.err = e.message; }
    },
    async lock(id) {
      try { await BasisAPI.lockBatch(id); this.$emit("refresh"); } catch (e) { this.err = e.message; }
    },
    async promote(id) {
      try { await BasisAPI.promoteBatch(id); this.$emit("refresh"); } catch (e) { this.err = e.message; }
    },
    async voidSnap(id) {
      this.err = "";
      try { await BasisAPI.voidFunding(id); this.$emit("refresh"); } catch (e) { this.err = e.message; }
    }
  },
  template: `
  <div>
    <div class="panel">
      <h3>新建结算批次</h3>
      <div class="row">
        <input v-model="title" style="max-width:280px" />
        <button class="btn" @click="create">生成草稿</button>
      </div>
      <div class="err" v-if="err">{{ err }}</div>
    </div>
    <div class="panel">
      <h3>费率台账体检
        <span class="tag" :class="conflicts.length ? 'bad' : 'ok'">
          {{ conflicts.length ? conflicts.length + ' 处冲突' : '一致' }}
        </span>
      </h3>
      <p class="meta" v-if="conflicts.length">作废快照仍挂已结算台账：费率锚点已丢，须先处置，不得按已清刷绿。</p>
      <table>
        <thead><tr><th>快照</th><th>快照状态</th><th>在账</th><th>已结算</th><th>作废</th><th>体检</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="r in (board || [])" :key="r.id">
            <td>{{ r.code }}</td>
            <td><span class="tag" :class="r.status==='void' ? 'bad' : (r.status==='settled' ? 'ok' : 'warn')">{{ r.status }}</span></td>
            <td>{{ (r.ledger_accrued||0) + (r.ledger_settled||0) }}</td>
            <td>{{ r.ledger_settled }}</td>
            <td>{{ r.ledger_void }}</td>
            <td><span class="tag" :class="r.consistent === false ? 'bad' : 'ok'">{{ r.issue || '一致' }}</span></td>
            <td><button class="btn secondary" v-if="r.status==='accrued'" @click="voidSnap(r.id)">作废</button></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="panel">
      <h3>结算批次</h3>
      <table>
        <thead><tr><th>编码</th><th>标题</th><th>状态</th><th>官方</th><th>费率条数</th><th>MTM合计</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="r in batches" :key="r.id">
            <td>{{ r.code }}</td><td>{{ r.title }}</td><td>{{ r.status }}</td>
            <td>{{ r.official }}</td><td>{{ r.funding_count }}</td><td>{{ r.mtm_total }}</td>
            <td>
              <button class="btn secondary" v-if="r.status==='draft'" @click="lock(r.id)">锁定</button>
              <button class="btn" v-if="r.status==='locked'" @click="promote(r.id)">升正</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>`
};
