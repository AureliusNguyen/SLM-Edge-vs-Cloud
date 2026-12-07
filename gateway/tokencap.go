package main

import "maps"

// localMaxTokens bounds one local answer. Ollama serves one request at a time, so a single
// runaway generation would otherwise hold up every request queued behind it.
const localMaxTokens = 512

// withLocalTokenCap returns a copy, so a cascade that escalates still sends the cloud the
// caller's full budget (gpt-oss spends part of it on hidden reasoning).
func withLocalTokenCap(body map[string]any) map[string]any {
	capped := maps.Clone(body)

	if n, ok := body["max_tokens"].(float64); !ok || n > localMaxTokens {
		capped["max_tokens"] = localMaxTokens
	}

	return capped
}
