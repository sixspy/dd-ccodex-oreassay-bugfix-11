window.OADashboard = {
  props: ["refreshKey"],
  data() { return { d: null, err: "" }; },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      try { this.d = await OAApi.dashboard(); this.err = ""; }
      catch (e) { this.err = e.message; }
    }
  },
  template: `
  <div class="view-dashboard">
    <h2 class="section-title">化验交割总览</h2>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="msg err" v-if="d && d.official_cert_conflicts">
      双证未拒写账实漂移：{{ d.official_cert_conflicts }} 个矿样并存多张正式证，齐套数已按矿样去重，叠证单列冲突、禁假绿。
    </div>
    <div class="grid-cards" v-if="d">
      <div class="stat" v-for="(v,k) in statMap" :key="k"><div class="k">{{ k }}</div><div class="v">{{ v }}</div></div>
    </div>
    <div class="panel" v-if="d">
      <h3>业务骨架</h3>
      <p>{{ d.skeleton }}</p>
      <h3>H3 备择写路径</h3>
      <ul><li v-for="(h,i) in d.h3_candidates" :key="i">{{ h }}</li></ul>
      <div class="panel" v-if="d.official_cert_conflict_samples && d.official_cert_conflict_samples.length">
        <h3>叠证冲突清单（待退样作废）</h3>
        <table class="data-table">
          <thead><tr><th>sample_id</th><th>official 行数</th></tr></thead>
          <tbody>
            <tr v-for="c in d.official_cert_conflict_samples" :key="c.sample_id" class="row-bad">
              <td>{{ c.sample_id }}</td><td>{{ c.official_rows }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <h3>矿批状态分布</h3>
      <div class="grid-cards">
        <div class="stat" v-for="(v,k) in d.lots_by_status" :key="k">
          <div class="k">{{ k }}</div><div class="v">{{ v }}</div>
        </div>
      </div>
    </div>
  </div>`,
  computed: {
    statMap() {
      if (!this.d) return {};
      const d = this.d;
      return {
        "矿山": d.mines,
        "矿批": d.ore_lots,
        "已封样": d.samples_sealed,
        "待封样": d.samples_draft,
        "正式证(齐套/矿样)": d.official_grade_certs,
        "正式证(账上行)": d.official_cert_rows,
        "叠证冲突": d.official_cert_conflicts,
        "扣湿锁定": d.moisture_locked,
        "交割回写": d.settle_posted,
        "发运放行": d.ship_released,
        "在检批次": d.assay_running,
        "开放退样": d.open_rejects,
        "化验台": d.lab_benches,
      };
    },
  },
};
