export interface WorkspaceEntitlements {

    workspace_id: number;

    plan: string;

    commercial_services: Record<string, boolean>;

    features: Record<string, boolean>;

    limits: Record<string, number>;

    navigation_items?: Record<string, boolean | undefined>;

    navigation_domains?: Record<string, boolean | undefined>;

    pages?: Record<string, boolean | undefined>;

}