package core

// 接入应用 (#150) 与连接总开关：读取并切换 config.toml 中各外部聊天平台模块的启用状态，
// 停用时仅写入 `disabled = true` 保留凭据，并同步热卸载/重连受影响的角色引擎。

import (
	"net/http"
	"strings"
)

// PlatformModule is one row of the 接入应用 page.
//
// State is "enabled" when at least one configured entry is active, "disabled"
// when every configured entry is disabled, and "not_configured" when none are found.
type PlatformModule struct {
	Name     string   `json:"name"`
	Label    string   `json:"label"`
	State    string   `json:"state"`
	Enabled  []string `json:"enabled,omitempty"`  // projects with an active section
	Disabled []string `json:"disabled,omitempty"` // projects whose sections are all disabled
	// AddPath is the setup wizard's add-platform entry for this module (SetupWizard add mode).
	AddPath string `json:"add_path"`
}

// PlatformConnectionsSummary 汇总所有已配置的外部聊天平台连接状态，供角色管理页总开关使用。
type PlatformConnectionsSummary struct {
	Configured bool     `json:"configured"`
	Enabled    bool     `json:"enabled"`
	Platforms  []string `json:"platforms,omitempty"`
	Roles      []string `json:"roles,omitempty"`
}

// moduleRowOrder is the order the page lists apps in: the three chat apps the owner named, then
// DSH itself (the shell the plugins load into).
var moduleRowOrder = []string{"qq", "discord", "feishu", "dsh"}

// connectionModuleOrder 覆盖所有通过 config.toml 驱动角色引擎的外部平台模块。
var connectionModuleOrder = []string{"qq", "discord", "feishu", "cloud_web"}

// moduleRowLabels are the display names; QQ and 飞书 are not translated (the wizard shows them
// as-is too, bridge/web/src/pages/Setup/SetupWizard.tsx platform cards).
var moduleRowLabels = map[string]string{
	"qq":        "QQ",
	"discord":   "Discord",
	"feishu":    "飞书 / Lark",
	"dsh":       "DSH",
	"cloud_web": "自建平台",
}

// SetPlatformModules wires the module listing to config.ModuleStates (cmd/cc-connect,
// the only package that imports both config and core).
func (m *ManagementServer) SetPlatformModules(fn func() map[string]PlatformModule) {
	m.platformModules = fn
}

// SetPlatformModuleSet 注入切换单个模块或全部外部平台（module="all"）启用状态的回调。
func (m *ManagementServer) SetPlatformModuleSet(fn func(module string, enabled bool) ([]string, error)) {
	m.platformModuleSet = fn
}

// platformModuleRows builds rows for config.toml modules and for the DSH web and desktop profiles.
func (m *ManagementServer) platformModuleRows(fromConfig map[string]PlatformModule) []PlatformModule {
	rows := make([]PlatformModule, 0, len(moduleRowOrder))
	for _, name := range moduleRowOrder {
		row, ok := fromConfig[name]
		if !ok {
			row = PlatformModule{Name: name}
		}
		row.Name = name
		row.Label = moduleRowLabels[name]
		switch {
		case len(row.Enabled) > 0:
			row.State = "enabled"
		case len(row.Disabled) > 0:
			row.State = "disabled"
		default:
			row.State = "not_configured"
		}
		// The wizard takes the module name as its platform parameter (addPlatformMode).
		row.AddPath = "/setup?add=1&platform=" + name
		rows = append(rows, row)
	}
	// A working DSH profile can still be reported when the other profile is broken.
	for i := range rows {
		if rows[i].Name != "dsh" {
			continue
		}
		enabled, disabled, _ := ListDSHModuleProfiles()
		switch {
		case len(enabled) > 0:
			rows[i].State = "enabled"
		case len(disabled) > 0:
			rows[i].State = "disabled"
		default:
			rows[i].State = "not_configured"
		}
		// DSH is configured on its own page (setup wizard's DSH step), not by a platform param.
		rows[i].AddPath = "/setup?add=1&platform=dsh"
	}
	return rows
}

func platformConnectionsSummary(fromConfig map[string]PlatformModule) PlatformConnectionsSummary {
	var out PlatformConnectionsSummary
	seenRoles := map[string]bool{}
	for _, name := range connectionModuleOrder {
		st, ok := fromConfig[name]
		if !ok || len(st.Enabled)+len(st.Disabled) == 0 {
			continue
		}
		out.Configured = true
		out.Platforms = append(out.Platforms, moduleRowLabels[name])
		if len(st.Enabled) > 0 {
			out.Enabled = true
		}
		for _, r := range st.Enabled {
			if !seenRoles[r] {
				seenRoles[r] = true
				out.Roles = append(out.Roles, r)
			}
		}
		for _, r := range st.Disabled {
			if !seenRoles[r] {
				seenRoles[r] = true
				out.Roles = append(out.Roles, r)
			}
		}
	}
	return out
}

// handleModules 处理 GET /api/v1/modules（查询模块状态）与 POST /api/v1/modules（切换单个或全部平台模块启停）。
func (m *ManagementServer) handleModules(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodPost {
		mgmtError(w, http.StatusMethodNotAllowed, "GET or POST only")
		return
	}
	resp := map[string]any{}
	if r.Method == http.MethodPost {
		if m.platformModuleSet == nil {
			mgmtError(w, http.StatusServiceUnavailable, "module switch not available")
			return
		}
		var req struct {
			Module  string `json:"module"`
			Enabled *bool  `json:"enabled"`
		}
		if !decodeBody(w, r, &req) {
			return
		}
		mod := strings.ToLower(strings.TrimSpace(req.Module))
		if mod == "" || req.Enabled == nil {
			mgmtError(w, http.StatusBadRequest, "module and enabled are required")
			return
		}
		if mod == "lark" {
			mod = "feishu"
		}
		if mod != "all" {
			valid := false
			for _, allowed := range connectionModuleOrder {
				if mod == allowed {
					valid = true
					break
				}
			}
			if !valid {
				mgmtError(w, http.StatusBadRequest, "unsupported module: "+mod)
				return
			}
		}
		changed, err := m.platformModuleSet(mod, *req.Enabled)
		if err != nil {
			mgmtError(w, http.StatusBadRequest, err.Error())
			return
		}
		resp["changed"] = changed
	}

	fromConfig := map[string]PlatformModule{}
	if m.platformModules != nil {
		if loaded := m.platformModules(); loaded != nil {
			fromConfig = loaded
		}
	}
	rows := m.platformModuleRows(fromConfig)
	configured := 0
	for _, row := range rows {
		if row.State != "not_configured" {
			configured++
		}
	}
	resp["modules"] = rows
	resp["configured"] = configured
	resp["connections"] = platformConnectionsSummary(fromConfig)
	mgmtJSON(w, http.StatusOK, resp)
}
