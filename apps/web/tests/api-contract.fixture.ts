import type { components } from "../lib/api.generated";

export const validQuestion: components["schemas"]["Question"] = {
  text: "Laptop cho học lập trình",
};

// @ts-expect-error The API contract requires Question.text.
export const questionWithoutRequiredText: components["schemas"]["Question"] = {};

// Search requires explicit confirmation. The server supplies the other defaults.
export const minimalSearch: components["schemas"]["Search"] = { confirmed: true };

// @ts-expect-error Omitting confirmation must not silently start a search.
export const missingConfirmation: components["schemas"]["Search"] = {};

// @ts-expect-error A negative confirmation is not a valid search either.
export const rejectedSearch: components["schemas"]["Search"] = { confirmed: false };
