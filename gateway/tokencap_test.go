package main

import "testing"

func TestWithLocalTokenCap(t *testing.T) {
	cases := []struct {
		name string
		in   any
		want any
	}{
		{"over the cap", 4096.0, localMaxTokens},
		{"under the cap", 100.0, 100.0},
		{"missing", nil, localMaxTokens},
	}

	for _, c := range cases {
		body := map[string]any{"model": "x"}

		if c.in != nil {
			body["max_tokens"] = c.in
		}

		capped := withLocalTokenCap(body)

		if capped["max_tokens"] != c.want {
			t.Errorf("%s: got %v, want %v", c.name, capped["max_tokens"], c.want)
		}

		if body["max_tokens"] != c.in {
			t.Errorf("%s: original body changed to %v", c.name, body["max_tokens"])
		}
	}
}
