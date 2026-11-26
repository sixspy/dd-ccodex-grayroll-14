import { api } from "../api.js";
const { ref, onMounted } = Vue;
export const HistoryView = {
  setup() {
    const items = ref([]); const contention = ref([]); const err = ref("");
    async function reload() {
      err.value = "";
      try {
        const res = await api("/api/history");
        items.value = res.items || [];
        contention.value = res.contention || [];
      }
      catch (e) { err.value = e.message || String(e); }
    }
    onMounted(reload);
    return { items, contention, err, reload };
  },
  template: `
  <div class="grid">
    <div class="panel span-7">
      <h2>变更历史</h2>
      <div class="err" v-if="err">{{ err }}</div>
      <table>
        <thead><tr><th>时间动作</th><th>开关</th><th>环境</th><th>详情</th><th>操作者</th></tr></thead>
        <tbody>
          <tr v-for="it in items" :key="it.id">
            <td>{{ it.action }}</td><td>{{ it.flag_key || '-' }}</td><td>{{ it.env_code || '-' }}</td>
            <td>{{ it.detail }}</td><td>{{ it.actor }}</td>
          </tr>
        </tbody>
      </table>
      <button class="btn secondary" style="margin-top:0.7rem" @click="reload">刷新</button>
    </div>
    <div class="panel span-5">
      <h2>争用核销（单列）</h2>
      <p class="hint">互斥闸败方核销记录，不与取舍（变更历史）混写。</p>
      <table>
        <thead><tr><th>互斥闸</th><th>败方</th><th>胜方</th></tr></thead>
        <tbody>
          <tr v-for="c in contention" :key="c.id">
            <td><code>{{ c.lock_key }}</code></td><td>{{ c.loser }}</td><td>{{ c.winner }}</td>
          </tr>
          <tr v-if="!contention.length"><td colspan="3" class="muted">暂无争用核销</td></tr>
        </tbody>
      </table>
    </div>
  </div>`
};
