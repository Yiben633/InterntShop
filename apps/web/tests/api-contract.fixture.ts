import type { components } from "../lib/api.generated";

export const validQuestion: components["schemas"]["Question"] = {
  text: "Laptop cho học lập trình",
};

// @ts-expect-error The API contract requires Question.text.
export const questionWithoutRequiredText: components["schemas"]["Question"] = {};
