import { api } from "../api.js";
const { ref, onMounted } = Vue;
export const StubsView = {
  setup() {
    const remote = ref(null); const exp = ref(null); const err = ref("");
    const expForm = ref({ flag_key: "ui.dark_nav", env_code: "prod", experiment_id: "EXP-9001", experiment_state: "stopped" });
    const expResult = ref(null);
    async function reload() {
      remote.value = await api("/api/stubs/remote-push");
      exp.value = await api("/api/stubs/experiment-bridge");
    }
    async function touchRemote() {
      err.value = "";
      try { await api("/api/stubs/remote-push/run", { method: "POST", body: "{}" }); }
      catch (e) { err.value = e.message || String(e); }
    }
    async function linkExp() {
      err.value = ""; expResult.value = null;
      try {
        expResult.value = await api("/api/stubs/experiment-bridge/link", { method: "POST", body: JSON.stringify(expForm.value) });
        await reload();
      } catch (e) { err.value = e.message || String(e); }
    }
    onMounted(reload);
    return { remote, exp, err, expForm, expResult, touchRemote, linkExp, reload };
  },
  template: `
  <div class="grid">
    <div class="panel span-6">
      <h2>远程配置推送空桩</h2>
      <p class="muted">题面可点名；当前必须 501。</p>
      <pre>{{ remote }}</pre>
      <button class="btn secondary" @click="touchRemote">尝试推送</button>
    </div>
    <div class="panel span-6">
      <h2>实验平台桥接</h2>
      <p class="muted">grayroll-14 甲路径：仅运行中实验可联接，非运行态拒写（正式零增）。</p>
      <pre>{{ exp }}</pre>
      <div class="field"><label>开关键</label><input v-model="expForm.flag_key" /></div>
      <div class="field"><label>环境</label>
        <select v-model="expForm.env_code"><option>dev</option><option>staging</option><option>prod</option></select>
      </div>
      <div class="field"><label>实验号</label><input v-model="expForm.experiment_id" /></div>
      <div class="field"><label>实验状态</label>
        <select v-model="expForm.experiment_state">
          <option>running</option><option>stopped</option><option>paused</option><option>completed</option><option>draft</option>
        </select>
      </div>
      <button class="btn" @click="linkExp">发起联接</button>
      <pre v-if="expResult" style="margin-top:0.6rem">{{ expResult }}</pre>
    </div>
    <div class="span-12 err" v-if="err">{{ err }}</div>
  </div>`
};
