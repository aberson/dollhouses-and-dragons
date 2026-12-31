export function settings() {
  return {
    picture_style_default: "Soft watercolor",
    picture_rules: [
      { key: "picture_rule_gentle" as const, sentence: "Gentle scenes only." },
      { key: "picture_rule_kind_creatures" as const, sentence: "Kind creatures only." },
      { key: "picture_rule_no_words" as const, sentence: "Leave lettering out." },
    ],
    picture_style_max: 400,
    values: {
      picture_style: "",
      picture_rule_gentle: true,
      picture_rule_kind_creatures: true,
      picture_rule_no_words: true,
      suggest_interval_s: 55, drip_interval_s: 12, picture_interval_s: 90, suggestions_per_call: 3,
      suggestions_paused: false, pictures_paused: false, mic_paused: false,
      text_models: {
        suggest: { provider: "claude", model: "haiku" }, summary: { provider: "claude", model: "sonnet" },
      },
    },
    limits: {
      suggest_interval_s: { min: 41, max: 93, default: 55 },
      drip_interval_s: { min: 7, max: 17, default: 12 },
      picture_interval_s: { min: 60, max: 150, default: 90 },
      suggestions_per_call: { min: 2, max: 5, default: 3 },
    },
    text_model_choices: [
      { provider: "claude", model: "haiku", label: "Claude Haiku" },
      { provider: "claude", model: "sonnet", label: "Claude Sonnet" },
      { provider: "codex", model: "test-small", label: "Codex small" },
    ],
  };
}
