package acp

import (
	"context"
	"os"

	"github.com/chenhg5/cc-connect/core"
	"github.com/chenhg5/cc-connect/internal/accountquota"
)

// SupportsUsageReporting implements core.UsageCapability: 主动额度探查已禁用。
func (a *Agent) SupportsUsageReporting() bool {
	return false
}

func (a *Agent) GetUsage(ctx context.Context) (*core.UsageReport, error) {
	return a.GetUsageForModel(ctx, a.GetModel())
}

func (a *Agent) GetUsageForModel(_ context.Context, _ string) (*core.UsageReport, error) {
	return nil, accountquota.ErrUnsupportedAuth
}

// UsageEnvironment returns the credential environment used by the ACP process,
// including project and session overrides. Provider wrappers use the same
// snapshot so quota queries cannot silently read a different signed-in account.
func (a *Agent) UsageEnvironment() []string {
	a.mu.RLock()
	defer a.mu.RUnlock()
	return core.MergeEnv(core.MergeEnv(os.Environ(), a.extraEnv), a.sessionEnv)
}
