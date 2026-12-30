export interface paths {
    "/api/v1/health/ready": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Ready */
        get: operations["ready_api_v1_health_ready_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/intent": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Parse */
        post: operations["parse_api_v1_ai_intent_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ai/recommendations": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Recommend */
        post: operations["recommend_api_v1_ai_recommendations_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** ErrorDetail */
        ErrorDetail: {
            /**
             * Code
             * @constant
             */
            code: "CHECK_INPUT";
            /** Message */
            message: string;
            /** Fields */
            fields: (string | number)[][];
            /** Request Id */
            request_id: string;
            /**
             * Retryable
             * @constant
             */
            retryable: false;
        };
        /** ErrorEnvelope */
        ErrorEnvelope: {
            error: components["schemas"]["ErrorDetail"];
        };
        /** Intent */
        Intent: {
            /** Amount Vnd */
            amount_vnd: number | null;
            /**
             * Budget Op
             * @enum {string}
             */
            budget_op: "lt" | "lte" | "approx" | "none";
            /**
             * Budget Scope
             * @enum {string}
             */
            budget_scope: "laptop" | "basket" | "unknown";
            /** Ram Gb */
            ram_gb: number | null;
            /** Vram Gb */
            vram_gb: number | null;
            /** Weight G */
            weight_g: number | null;
            /** Discrete */
            discrete: boolean;
            /** Exclude Discrete */
            exclude_discrete: boolean;
            /** Mouse */
            mouse: boolean;
            /** Purposes */
            purposes: string[];
            /** Evidence */
            evidence: string[];
            /** Clarification */
            clarification: string | null;
        };
        /** IntentResponse */
        IntentResponse: {
            /**
             * Mode
             * @enum {string}
             */
            mode: "local" | "gemini";
            /** Warning */
            warning: string | null;
            intent: components["schemas"]["Intent"];
            /** Question */
            question: string | null;
            /**
             * Requires Confirmation
             * @constant
             */
            requires_confirmation: true;
        };
        /** Product */
        Product: {
            /** Sku */
            sku: string;
            /** Name */
            name: string;
            /** Price Vnd */
            price_vnd: number;
        };
        /** Question */
        Question: {
            /**
             * Text
             * @example Laptop lập trình, RAM 16 GB, GPU rời 6 GB, tối đa 20 triệu cả máy và chuột.
             */
            text: string;
        };
        /** Readiness */
        Readiness: {
            /**
             * Catalog
             * @constant
             */
            catalog: "synthetic";
            /** Available Laptops */
            available_laptops: number;
            /**
             * Mode
             * @enum {string}
             */
            mode: "local" | "gemini";
            /** Config Warning */
            config_warning: "MISSING_KEY" | null;
            /**
             * Provider Checked
             * @constant
             */
            provider_checked: false;
        };
        /** Recommendation */
        Recommendation: {
            /** Sku */
            sku: string;
            /** Name */
            name: string;
            /** Price Vnd */
            price_vnd: number;
            mouse: components["schemas"]["Product"] | null;
            /** Total Vnd */
            total_vnd: number;
            /** Budget Left Vnd */
            budget_left_vnd: number | null;
            /** Facts */
            facts: string[];
        };
        /** Recommendations */
        Recommendations: {
            /**
             * Mode
             * @enum {string}
             */
            mode: "filters" | "keyword" | "hybrid";
            /** Warning */
            warning: string | null;
            /** Items */
            items: components["schemas"]["Recommendation"][];
            /** Message */
            message: string;
        };
        /** Search */
        Search: {
            /**
             * Confirmed
             * @constant
             */
            confirmed: true;
            /** Amount Vnd */
            amount_vnd?: number | null;
            /**
             * Budget Op
             * @default none
             * @enum {string}
             */
            budget_op?: "lt" | "lte" | "none";
            /**
             * Budget Scope
             * @description Bắt buộc chọn phạm vi nếu có trần giá và kèm chuột.
             * @default basket
             * @enum {string}
             */
            budget_scope?: "laptop" | "basket";
            /** Ram Gb */
            ram_gb?: number | null;
            /** Vram Gb */
            vram_gb?: number | null;
            /** Weight G */
            weight_g?: number | null;
            /**
             * Discrete
             * @default false
             */
            discrete?: boolean;
            /**
             * Exclude Discrete
             * @description Loại GPU rời. Không bật cùng discrete.
             * @default false
             */
            exclude_discrete?: boolean;
            /**
             * Mouse
             * @default false
             */
            mouse?: boolean;
            /** Purposes */
            purposes?: string[];
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    ready_api_v1_health_ready_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Readiness"];
                };
            };
        };
    };
    parse_api_v1_ai_intent_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Question"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["IntentResponse"];
                };
            };
            /** @description Input không hợp lệ. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorEnvelope"];
                };
            };
        };
    };
    recommend_api_v1_ai_recommendations_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["Search"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["Recommendations"];
                };
            };
            /** @description Input không hợp lệ. */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ErrorEnvelope"];
                };
            };
        };
    };
}
