"use client";

import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import {
  ArrowLeft,
  ChevronDown,
  ChevronRight,
  Copy,
  RefreshCw,
} from "lucide-react";

import {
  useParams,
  useRouter,
} from "next/navigation";

import Navbar from "../../../../../components/Navbar";
import WorkspacePageStateBanner from "../../../../../components/WorkspacePageStateBanner";
import {
  resolveEvidenceRegistryPageFailure,
  type EvidenceRegistryPageFailure,
} from "../../../../../components/evidence-registry/evidenceRegistryPageState";
import { useWorkspaceTime } from "../../../../../components/WorkspaceTimeProvider";
import { formatWorkspaceDateOnly, formatWorkspaceDateTime } from "../../../../../lib/workspace-time";
import {
  api,
  type V2EvidenceRegistryDetail,
} from "../../../../../lib/api";

type UnknownRecord = Record<string, unknown>;

type EvidenceDetailSection = {
  title: string;
  fields: readonly string[];
};

type CompletenessField = {
  field: string;
  state: string;
  requirement: string;
  section: string;
  weight: number;
  value_present: boolean;
  description?: string;
};

type EvidenceCompleteness = {
  evidence_type: string;
  score: number;
  required?: {
    total: number;
    present: number;
    missing: number;
  };
  conditional?: {
    total: number;
    present: number;
    missing: number;
  };
  optional?: {
    total: number;
    present: number;
    missing: number;
  };
  derived_present?: number;
  not_applicable?: number;
  missing_required_fields?: string[];
  missing_conditional_fields?: string[];
  present_fields?: string[];
  fields?: CompletenessField[];
};

const EVIDENCE_DETAIL_CONTRACTS: Record<
  string,
  readonly EvidenceDetailSection[]
> = {
  TRADE: [
    {
      title: "Identity",
      fields: [
        "trade_id",
        "broker_trade_id",
        "trade_reference",
        "parent_trade_id",
      ],
    },
    {
      title: "Lifecycle",
      fields: [
        "trade_status",
        "side",
        "executed_at",
        "opened_at",
        "closed_at",
        "duration",
      ],
    },
    {
      title: "Instrument",
      fields: [
        "symbol",
        "asset_class",
        "exchange",
        "market",
        "contract_size",
        "point_size",
      ],
    },
    {
      title: "Execution",
      fields: [
        "entry_price",
        "exit_price",
        "average_entry_price",
        "average_exit_price",
        "volume",
        "quote_quantity",
        "entry_execution",
        "exit_execution",
        "order_id",
        "position_id",
        "deal_id",
      ],
    },
    {
      title: "Financial",
      fields: [
        "realized_pnl",
        "gross_pnl",
        "net_pnl",
        "commission",
        "commission_asset",
        "fees",
        "role",
        "swap",
        "slippage",
      ],
    },
    {
      title: "Strategy",
      fields: [
        "strategy_id",
        "strategy_name",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "provider",
        "platform",
        "account_id",
        "account_name",
        "environment",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  ORDER: [
    {
      title: "Identity",
      fields: [
        "order_id",
        "client_order_id",
        "parent_order_id",
      ],
    },
    {
      title: "Instruction",
      fields: [
        "symbol",
        "side",
        "order_type",
        "quantity",
        "filled_quantity",
        "remaining_quantity",
        "average_fill_price",
        "limit_price",
        "stop_price",
        "time_in_force",
      ],
    },
    {
      title: "Lifecycle",
      fields: [
        "status",
        "created_at",
        "updated_at",
        "closed_at",
      ],
    },
    {
      title: "Account & Strategy",
      fields: [
        "account_id",
        "account_name",
        "provider",
        "strategy_id",
        "strategy_name",
      ],
    },
    {
      title: "Relationships",
      fields: [
        "execution_id",
        "position_id",
        "deal_id",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  EXECUTION: [
    {
      title: "Identity",
      fields: [
        "execution_id",
        "order_id",
        "deal_id",
      ],
    },
    {
      title: "Execution",
      fields: [
        "symbol",
        "side",
        "quantity",
        "execution_price",
        "execution_time",
        "entry_exit_classification",
        "market_position",
      ],
    },
    {
      title: "Execution Quality",
      fields: [
        "slippage",
        "commission",
        "fees",
        "exchange",
        "server_name",
      ],
    },
    {
      title: "Account",
      fields: [
        "account_id",
        "account_name",
        "provider",
        "platform",
        "currency",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  POSITION: [
    {
      title: "Identity",
      fields: [
        "position_id",
        "symbol",
      ],
    },
    {
      title: "Exposure",
      fields: [
        "side",
        "quantity",
        "average_price",
        "open_price",
        "current_price",
        "market_value",
        "exposure",
      ],
    },
    {
      title: "Lifecycle",
      fields: [
        "position_status",
        "opened_at",
        "updated_at",
        "closed_at",
      ],
    },
    {
      title: "Financial & Risk",
      fields: [
        "unrealized_pnl",
        "realized_pnl",
        "margin_used",
        "leverage",
      ],
    },
    {
      title: "Relationships",
      fields: [
        "trade_id",
        "order_id",
        "execution_id",
      ],
    },
    {
      title: "Account & Provenance",
      fields: [
        "account_id",
        "account_name",
        "provider",
        "platform",
        "environment",
        "currency",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  DEAL: [
    {
      title: "Identity",
      fields: [
        "deal_id",
        "execution_id",
        "order_id",
        "position_id",
      ],
    },
    {
      title: "Execution",
      fields: [
        "deal_type",
        "side",
        "symbol",
        "quantity",
        "price",
        "deal_time",
      ],
    },
    {
      title: "Financial",
      fields: [
        "realized_pnl",
        "commission",
        "fees",
        "swap",
      ],
    },
    {
      title: "Account & Provenance",
      fields: [
        "account_id",
        "account_name",
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  DEPOSIT: [
    {
      title: "Funding Activity",
      fields: [
        "amount",
        "activity_kind",
        "source_deal_id",
        "timestamp",
      ],
    },
    {
      title: "Account",
      fields: [
        "account_id",
        "account_name",
        "currency",
        "provider_reference",
      ],
    },
    {
      title: "Source",
      fields: [
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  WITHDRAWAL: [
    {
      title: "Funding Activity",
      fields: [
        "amount",
        "activity_kind",
        "source_deal_id",
        "timestamp",
      ],
    },
    {
      title: "Account",
      fields: [
        "account_id",
        "account_name",
        "currency",
        "provider_reference",
      ],
    },
    {
      title: "Source",
      fields: [
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  ACCOUNT: [
    {
      title: "Identity",
      fields: [
        "account_id",
        "account_number",
        "provider_account_id",
        "provider_account_key",
        "user_id",
        "account_name",
        "account_type",
        "date_opened",
        "date_funded",
      ],
    },
    {
      title: "Environment & State",
      fields: [
        "provider",
        "platform",
        "environment",
        "account_state",
        "trading_enabled",
        "read_only",
        "can_trade",
        "can_withdraw",
        "can_deposit",
        "permissions",
        "access_rights",
        "investor_mode",
      ],
    },
    {
      title: "Financial Configuration",
      fields: [
        "currency",
        "leverage",
        "margin_mode",
        "hedging_enabled",
        "netting_enabled",
        "maker_commission",
        "taker_commission",
        "buyer_commission",
        "seller_commission",
        "commission_rates",
      ],
    },
    {
      title: "Provider Controls",
      fields: [
        "brokered",
        "require_self_trade_prevention",
        "prevent_sor",
      ],
    },
    {
      title: "Infrastructure",
      fields: [
        "broker",
        "server_name",
        "broker_id",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  BALANCE: [
    {
      title: "Snapshot",
      fields: [
        "timestamp",
        "account_id",
        "provider_account_id",
        "currency",
        "balance_asset",
        "transaction_id",
        "activity_kind",
      ],
    },
    {
      title: "Financial",
      fields: [
        "balance",
        "free",
        "locked",
        "funds_in_order",
        "cash",
        "available_cash",
        "balance_delta",
        "closed_trade_profit_loss",
        "trade_fee",
        "deposits",
        "withdrawals",
      ],
    },
    {
      title: "Source",
      fields: [
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  EQUITY: [
    {
      title: "Snapshot",
      fields: [
        "timestamp",
        "account_id",
        "currency",
      ],
    },
    {
      title: "Equity",
      fields: [
        "equity",
        "balance",
        "unrealized_pnl",
        "realized_pnl",
      ],
    },
    {
      title: "Source",
      fields: [
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  MARGIN: [
    {
      title: "Snapshot",
      fields: [
        "timestamp",
        "account_id",
        "currency",
      ],
    },
    {
      title: "Margin Utilization",
      fields: [
        "used_margin",
        "position_margin",
        "initial_margin",
        "intraday_margin",
        "maintenance_margin",
      ],
    },
    {
      title: "Margin Capacity",
      fields: [
        "buying_power",
        "excess_initial_margin",
        "excess_maintenance_margin",
        "free_margin",
        "margin_level",
      ],
    },
    {
      title: "Source",
      fields: [
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  BUYING_POWER: [
    {
      title: "Snapshot",
      fields: [
        "timestamp",
        "account_id",
        "currency",
      ],
    },
    {
      title: "Capacity",
      fields: [
        "buying_power",
        "available_margin",
        "available_equity",
        "maximum_position_value",
      ],
    },
    {
      title: "Risk",
      fields: [
        "leverage",
        "available_risk",
      ],
    },
    {
      title: "Source",
      fields: [
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  SYMBOL: [
    {
      title: "Identity",
      fields: [
        "symbol",
        "symbol_id",
        "display_name",
        "canonical_instrument",
      ],
    },
    {
      title: "Classification",
      fields: [
        "asset_class",
        "exchange",
        "market",
        "currency",
      ],
    },
    {
      title: "Contract",
      fields: [
        "contract_size",
        "tick_size",
        "tick_value",
        "point_size",
        "price_precision",
      ],
    },
    {
      title: "Trading State",
      fields: [
        "trading_status",
        "trading_enabled",
        "expiration_date",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "provider",
        "provider_identifier",
        "source",
        "provenance_level",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  PRICE: [
    {
      title: "Snapshot",
      fields: [
        "symbol",
        "timestamp",
        "price",
        "price_type",
        "source",
      ],
    },
    {
      title: "Quote",
      fields: [
        "bid",
        "ask",
        "spread",
        "bid_size",
        "ask_size",
      ],
    },
    {
      title: "Market",
      fields: [
        "open",
        "high",
        "low",
        "close",
        "last",
        "volume",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "provider",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  GATEWAY: [
    {
      title: "Gateway Identity",
      fields: [
        "gateway_id",
        "gateway_name",
        "gateway_type",
        "gateway_version",
        "provider",
        "vendor",
      ],
    },
    {
      title: "Endpoint & Transport",
      fields: [
        "host",
        "port",
        "protocol",
        "transport",
        "endpoint_url",
        "secure_connection",
        "implementation",
      ],
    },
    {
      title: "Connection State",
      fields: [
        "connection_status",
        "active",
        "connected_at",
        "disconnected_at",
        "last_heartbeat",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  SESSION: [
    {
      title: "Session Identity",
      fields: [
        "session_id",
        "provider",
        "gateway_type",
        "gateway_version",
      ],
    },
    {
      title: "Session State",
      fields: [
        "session_status",
        "authenticated",
        "login_time",
        "logout_time",
        "expiration_time",
        "reconnect_count",
      ],
    },
    {
      title: "Network",
      fields: [
        "remote_address",
        "local_address",
        "last_heartbeat",
        "heartbeat_interval_seconds",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  AUTHENTICATION: [
    {
      title: "Authentication",
      fields: [
        "authentication_id",
        "authentication_method",
        "authenticated",
        "provider",
        "account_id",
        "organization",
      ],
    },
    {
      title: "Credentials & Permissions",
      fields: [
        "api_key_present",
        "certificate_present",
        "token_present",
        "token_expiration",
        "permissions",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  ENDPOINT: [
    {
      title: "Endpoint Identity",
      fields: [
        "endpoint_id",
        "endpoint_name",
        "endpoint_url",
        "provider",
      ],
    },
    {
      title: "Transport",
      fields: [
        "host",
        "port",
        "protocol",
        "transport",
        "secure",
      ],
    },
    {
      title: "Availability",
      fields: [
        "available",
        "latency_ms",
        "timeout_seconds",
        "rate_limit",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  CONNECTION: [
    {
      title: "Connection Identity",
      fields: [
        "connection_id",
        "provider_connection_id",
        "provider",
      ],
    },
    {
      title: "Connection State",
      fields: [
        "connection_status",
        "established_at",
        "closed_at",
        "reconnect_attempts",
      ],
    },
    {
      title: "Network",
      fields: [
        "remote_ip",
        "remote_port",
        "local_ip",
        "local_port",
        "encrypted",
        "compression_enabled",
      ],
    },
    {
      title: "Traffic",
      fields: [
        "bytes_sent",
        "bytes_received",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  INSTRUMENT: [
    {
      title: "Identity",
      fields: [
        "instrument_id",
        "security_id",
        "symbol",
        "symbol_description",
      ],
    },
    {
      title: "Classification",
      fields: [
        "security_type",
        "asset_class",
        "exchange",
        "market",
        "currency",
        "base_currency",
        "quote_currency",
      ],
    },
    {
      title: "Contract",
      fields: [
        "contract_size",
        "tick_size",
        "tick_value",
        "minimum_quantity",
        "maximum_quantity",
        "quantity_increment",
      ],
    },
    {
      title: "Trading State",
      fields: [
        "trading_enabled",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  MARKET_DATA: [
    {
      title: "Market Identity",
      fields: [
        "market_data_id",
        "symbol",
        "asset_class",
        "exchange",
        "market",
      ],
    },
    {
      title: "Market Snapshot",
      fields: [
        "bid",
        "ask",
        "last",
        "open_price",
        "high_price",
        "low_price",
        "close_price",
        "volume",
        "open_interest",
        "market_timestamp",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  QUOTE: [
    {
      title: "Quote Identity",
      fields: [
        "quote_id",
        "symbol",
        "asset_class",
        "exchange",
        "market",
      ],
    },
    {
      title: "Executable Quote",
      fields: [
        "bid_price",
        "ask_price",
        "bid_size",
        "ask_size",
        "spread",
        "quote_timestamp",
        "executable",
      ],
    },
    {
      title: "Provenance",
      fields: [
        "provider",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  HISTORY: [
    {
      title: "Coverage",
      fields: [
        "period",
        "from_time",
        "to_time",
        "history_status",
      ],
    },
    {
      title: "Coverage Counts",
      fields: [
        "total_orders",
        "total_executions",
        "total_trades",
        "total_deals",
        "total_positions",
      ],
    },
    {
      title: "Provider",
      fields: [
        "provider",
        "account_id",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  ACTIVITY: [
    {
      title: "Identity",
      fields: [
        "activity_id",
        "activity_type",
        "category",
      ],
    },
    {
      title: "Event",
      fields: [
        "severity",
        "message",
        "source",
        "occurred_at",
      ],
    },
    {
      title: "Relationships",
      fields: [
        "reference_id",
        "user_id",
        "terminal_id",
        "broker_id",
        "server_id",
      ],
    },
    {
      title: "Details",
      fields: [
        "details",
        "provider",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  DIVIDEND_INCOME: [
    {
      title: "Dividend / Income Activity",
      fields: [
        "transaction_id",
        "description",
        "amount",
        "timestamp",
        "account_id",
        "currency",
        "asset_class",
        "symbol",
        "conid",
        "security_id",
        "security_id_type",
        "provider_reference",
      ],
    },
    {
      title: "Source",
      fields: [
        "provider",
        "platform",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  FEE_COMMISSION: [
    {
      title: "Fee / Commission",
      fields: [
        "transaction_id",
        "activity_kind",
        "amount",
        "fee_amount",
        "commission",
        "currency",
        "account_id",
        "symbol",
        "order_id",
        "execution_id",
        "provider_reference",
      ],
    },
    {
      title: "Source",
      fields: [
        "provider",
        "platform",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],
  ADJUSTMENT: [
    {
      title: "Balance Adjustment",
      fields: [
        "transaction_id",
        "activity_kind",
        "amount",
        "adjustment_amount",
        "balance_delta",
        "currency",
        "account_id",
        "provider_reference",
      ],
    },
    {
      title: "Source",
      fields: [
        "provider",
        "platform",
        "source",
        "provenance_level",
        "native_identifiers",
        "evidence_hash",
        "synchronization",
      ],
    },
  ],

};

const FIELD_LABELS: Record<string, string> = {
  provider_report_surface: "Provider Report Surface",
  report_id: "Report ID",
  report_definition: "Report",
  product: "Product",
  coverage_status: "Coverage Status",
  supported: "Supported",
  reason: "Reason",
  statement_categories: "Statement Categories",
  provider_account_id: "Provider Account ID",
  account_number: "Account Number",
  account_type: "Account Type",
  can_trade: "Can Trade",
  can_withdraw: "Can Withdraw",
  can_deposit: "Can Deposit",
  trading_enabled: "Trading Enabled",
  read_only: "Read Only",
  access_rights: "Access Rights",
  brokered: "Brokered",
  require_self_trade_prevention: "Self-Trade Prevention Required",
  prevent_sor: "Prevent SOR",
  maker_commission: "Maker Commission",
  taker_commission: "Taker Commission",
  buyer_commission: "Buyer Commission",
  seller_commission: "Seller Commission",
  commission_rates: "Commission Rates",
  balance_asset: "Asset",
  free: "Available Balance",
  locked: "Funds in Order",
  funds_in_order: "Funds in Order",
  trade_id: "Trade ID",
  broker_trade_id: "Provider Trade ID",
  executed_at: "Executed At",
  quote_quantity: "Quote Quantity",
  commission_asset: "Fee Currency",
  role: "Role",
  trade_reference: "Trade Reference",
  sierra_report_surface: "Sierra Report Surface",
  metric_name: "Metric",
  daily_pnl: "Daily P/L",
  open_pnl: "Open P/L",
  closed_pnl: "Closed P/L",
  daily_net_pnl: "Daily Net P/L",
  last_trade_pnl: "Last Trade P/L",
  last_price_used: "Last Price Used",
  open_quantity: "Open Quantity",
  open_avg_price: "Open Average Price",
  total_fills_daily: "Total Fills (Daily)",
  total_profit: "Total Profit",
  total_loss: "Total Loss",
  num_trades: "Number of Trades",
  percent_profitable: "Percent Profitable",
  flat_to_flat_percent_profitable: "Flat-to-Flat % Profitable",
  total_quantity_filled: "Total Quantity Filled",
  total_flat_to_flat_trades: "Total Flat-to-Flat Trades",
  maximum_open_profit: "Maximum Open Profit",
  maximum_open_loss: "Maximum Open Loss",
  expectancy: "Expectancy",
  average_trade: "Average Trade",
  avg_winner: "Average Winner",
  avg_loser: "Average Loser",
  largest_winner: "Largest Winner",
  largest_loser: "Largest Loser",
  entry_efficiency: "Entry Efficiency",
  exit_efficiency: "Exit Efficiency",
  total_efficiency: "Total Efficiency",
  order_fills_start_datetime: "Order Fills Start Date-Time",
  first_fill: "First Fill",
  last_fill: "Last Fill",
  daily_date: "Daily Date",
  symbol_scope: "Symbol Scope",
  account_scope: "Account Scope",
  currency_display: "Currency Display",
  statistics_groups: "Statistics Groups",
  row_role: "Row Role",
  report_generated_at: "Report Generated At",
  parent_trade_id: "Parent Trade ID",
  trade_status: "Status",
  side: "Side",
  opened_at: "Opened At",
  closed_at: "Closed At",
  duration: "Duration",
  symbol: "Symbol",
  asset_class: "Asset Class",
  exchange: "Exchange",
  market: "Market",
  contract_size: "Contract Size",
  point_size: "Point Size",
  entry_price: "Entry Price",
  exit_price: "Exit Price",
  average_entry_price: "Average Entry",
  average_exit_price: "Average Exit",
  volume: "Volume",
  entry_execution: "Entry Execution",
  exit_execution: "Exit Execution",
  order_id: "Order Linkage",
  position_id: "Position Linkage",
  deal_id: "Deal Linkage",
  realized_pnl: "Realized P&L",
  gross_pnl: "Gross P&L",
  net_pnl: "Net P&L",
  commission: "Commission",
  fees: "Fees",
  swap: "Swap",
  slippage: "Slippage",
  strategy_id: "Strategy ID",
  strategy_name: "Strategy Name",
  client_order_id: "Client Order ID",
  parent_order_id: "Parent Order ID",
  order_type: "Order Type",
  quantity: "Quantity",
  filled_quantity: "Filled Quantity",
  remaining_quantity: "Remaining Quantity",
  average_fill_price: "Average Fill Price",
  limit_price: "Limit Price",
  stop_price: "Stop Price",
  time_in_force: "Time in Force",
  status: "Status",
  created_at: "Created At",
  updated_at: "Updated At",
  execution_id: "Execution ID",
  execution_price: "Execution Price",
  current_price: "Current Price",
  market_value: "Market Value",
  exposure: "Exposure",
  position_status: "Position Status",
  margin_used: "Margin Used",
  execution_time: "Execution Time",
  entry_exit_classification: "Entry / Exit Classification",
  market_position: "Market Position",
  account_id: "Account ID",
  account_name: "Account Name",
  date_opened: "Date Opened",
  date_funded: "Date Funded",
  provider: "Provider",
  platform: "Platform",
  currency: "Currency",
  environment: "Environment",
  account_state: "Account State",
  investor_mode: "Investor Mode",
  leverage: "Leverage",
  margin_mode: "Margin Mode",
  hedging_enabled: "Hedging Enabled",
  netting_enabled: "Netting Enabled",
  provider_account_key: "Provider Account Key",
  broker: "Broker",
  broker_id: "Broker ID",
  server_name: "Server",
  user_id: "User",
  source: "Source",
  provenance_level: "Provenance Level",
  native_identifiers: "Native Identifiers",
  evidence_hash: "Evidence Hash",
  synchronization: "Synchronization",
  timestamp: "Timestamp",
  activity_kind: "Activity Kind",
  activity_type: "Activity Type",
  category: "Category",
  severity: "Severity",
  message: "Message",
  occurred_at: "Occurred At",
  reference_id: "Reference ID",
  terminal_id: "Terminal ID",
  server_id: "Server ID",
  details: "Details",
  internal_order_id: "Internal Order ID",
  service_order_id: "Service Order ID",
  fill_execution_service_id: "Fill Execution Service ID",
  exchange_order_id: "Exchange Order ID",
  parent_internal_order_id: "Parent Internal Order ID",
  transaction_id: "Transaction ID",
  fee_amount: "Fee Amount",
  amount: "Amount",
  adjustment_amount: "Adjustment Amount",
  balance_delta: "Balance Delta",
  closed_trade_profit_loss: "Closed Trade P&L",
  trade_fee: "Trade Fee",
  trade_fee_currency: "Fee Currency",
  cash_balance: "Cash Balance",
  position_quantity_signed: "Signed Position Quantity",
  bid_price: "Bid",
  ask_price: "Ask",
  last_market_price: "Last Price",
  requested_price: "Requested Price",
  source_username: "Source Username",
  balance: "Balance",
  cash: "Cash",
  available_cash: "Available Cash",
  deposits: "Deposits",
  withdrawals: "Withdrawals",
  equity: "Equity",
  unrealized_pnl: "Unrealized P&L",
  used_margin: "Used Margin",
  free_margin: "Free Margin",
  margin_level: "Margin Level",
  maintenance_margin: "Maintenance Margin",
  initial_margin: "Initial Margin",
  intraday_margin: "Intraday Margin",
  position_margin: "Position Margin",
  buying_power: "Buying Power",
  excess_initial_margin: "Excess Initial Margin",
  excess_maintenance_margin: "Excess Maintenance Margin",
  available_margin: "Available Margin",
  available_equity: "Available Equity",
  maximum_position_value: "Maximum Position Value",
  available_risk: "Available Risk",
  symbol_id: "Provider Symbol ID",
  canonical_instrument: "Canonical Instrument",
  display_name: "Display Name",
  base_currency: "Base Currency",
  quote_currency: "Quote Currency",
  margin_currency: "Margin Currency",
  tick_size: "Tick Size",
  tick_value: "Tick Value",
  price_precision: "Price Precision",
  trading_status: "Trading Status",
  short_selling_allowed: "Short Selling Allowed",
  expiration_date: "Expiration Date",
  provider_identifier: "Provider Identifier",
  price: "Price",
  price_type: "Price Type",
  bid: "Bid",
  ask: "Ask",
  spread: "Spread",
  bid_size: "Bid Size",
  ask_size: "Ask Size",
  open: "Open",
  high: "High",
  low: "Low",
  close: "Close",
  last: "Last",
  bar_interval: "Bar Interval",
  period: "Period",
  from_time: "From",
  to_time: "To",
  history_status: "History Status",
  total_orders: "Orders Covered",
  total_executions: "Executions Covered",
  total_trades: "Trades Covered",
  total_deals: "Deals Covered",
  total_positions: "Positions Covered",
  activity_id: "Activity ID",
  schema_id: "Schema ID",
  schema_version: "Schema Version",
  evidence_role: "Evidence Role",
  description: "Description",
  record_type: "Record Type",
  section: "Section",
  provider_xml_tag: "Provider XML Tag",
  transaction_type: "Transaction Type",
  provider_reference: "Provider Reference",
  conid: "ConID",
  security_id_type: "Security ID Type",
  provider_platform: "Platform",
  deal_type: "Deal Type",
  deal_time: "Deal Time",
  open_price: "Open Price",
  average_price: "Average Price",
  gateway_id: "Gateway ID",
  gateway_name: "Gateway Name",
  gateway_type: "Gateway Type",
  gateway_version: "Gateway Version",
  vendor: "Vendor",
  host: "Host",
  port: "Port",
  protocol: "Protocol",
  transport: "Transport",
  endpoint_url: "Endpoint URL",
  secure_connection: "Secure Connection",
  implementation: "Implementation",
  connection_status: "Connection Status",
  active: "Active",
  connected: "Connected",
  connected_at: "Connected At",
  disconnected_at: "Disconnected At",
  last_heartbeat: "Last Heartbeat",
  session_id: "Session ID",
  gateway_account_id: "Gateway Account ID",
  session_status: "Session Status",
  expiration_time: "Expiration Time",
  authenticated: "Authenticated",
  heartbeat_interval_seconds: "Heartbeat Interval",
  reconnect_count: "Reconnect Count",
  remote_address: "Remote Address",
  local_address: "Local Address",
  authentication_id: "Authentication ID",
  authentication_method: "Authentication Method",
  organization: "Organization",
  api_key_present: "API Key Present",
  certificate_present: "Certificate Present",
  token_present: "Token Present",
  token_expiration: "Token Expiration",
  permissions: "Permissions",
  endpoint_id: "Endpoint ID",
  endpoint_name: "Endpoint Name",
  secure: "Secure",
  available: "Available",
  latency_ms: "Latency",
  timeout_seconds: "Timeout",
  rate_limit: "Rate Limit",
  connection_id: "Connection ID",
  provider_connection_id: "Provider Connection ID",
  established_at: "Established At",
  remote_ip: "Remote IP",
  remote_port: "Remote Port",
  local_ip: "Local IP",
  local_port: "Local Port",
  bytes_sent: "Bytes Sent",
  bytes_received: "Bytes Received",
  reconnect_attempts: "Reconnect Attempts",
  encrypted: "Encrypted",
  compression_enabled: "Compression Enabled",
  instrument_id: "Instrument ID",
  security_id: "Security ID",
  symbol_description: "Description",
  minimum_quantity: "Minimum Quantity",
  maximum_quantity: "Maximum Quantity",
  quantity_increment: "Quantity Increment",
  market_data_id: "Market Data ID",
  high_price: "High Price",
  low_price: "Low Price",
  close_price: "Close Price",
  open_interest: "Open Interest",
  market_timestamp: "Market Timestamp",
  quote_id: "Quote ID",
  quote_timestamp: "Quote Timestamp",
  executable: "Executable",
  strategy: "Strategy",
};

function hasValue(value: unknown): boolean {
  return !(
    value === null ||
    value === undefined ||
    value === ""
  );
}

function displayValue(value: unknown): string {
  if (!hasValue(value)) {
    return "Not captured";
  }

  if (typeof value === "boolean") {
    return value ? "Yes" : "No";
  }

  if (Array.isArray(value)) {
    return value.join(", ");
  }

  if (typeof value === "object") {
    try {
      return JSON.stringify(value);
    } catch {
      return "[Object]";
    }
  }

  return String(value);
}

function humanizeEnumToken(value: string): string {
  // Only presentation is changed. Source-native payloads and JSON views retain
  // their exact values. Identifier-like strings and lowercase metric keys do
  // not match this uppercase enum-token pattern.
  if (!/^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$/.test(value)) {
    return value;
  }

  const acronyms = new Set(["API", "HTTP", "HTTPS", "JSON", "XML", "URL", "UTC", "FX", "OMS", "EMS", "TTL", "UCS", "UEA", "TVS", "VAR", "MT4", "MT5", "IBKR", "PnL".toUpperCase()]);
  return value.split("_").map((part) =>
    acronyms.has(part)
      ? part
      : part.charAt(0) + part.slice(1).toLowerCase(),
  ).join(" ");
}

function fieldDisplayValue(value: unknown, label: string): string {
  const shown = displayValue(value);
  if (typeof value !== "string") return shown;

  // Preserve technical identifiers and provider-defined keys exactly as shown.
  if (/\b(id|key|hash|symbol|ticker|reference|identifier|token|secret)\b/i.test(label)) {
    return shown;
  }

  return humanizeEnumToken(value);
}

function formatTimestamp(value: unknown, timezone: string, locale: string, dateFormat: string): string {
  if (!hasValue(value)) {
    return "Not captured";
  }

  if (typeof value !== "string") {
    return displayValue(value);
  }

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return formatWorkspaceDateTime(date, timezone, {
    year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit",
    timeZoneName: "short", hour12: false,
  }, locale, dateFormat);
}

function formatDuration(
  openedAt: unknown,
  closedAt: unknown,
): string {
  if (
    typeof openedAt !== "string" ||
    typeof closedAt !== "string"
  ) {
    return "Not captured";
  }

  const open = new Date(openedAt).getTime();
  const close = new Date(closedAt).getTime();

  if (
    Number.isNaN(open) ||
    Number.isNaN(close) ||
    close < open
  ) {
    return "Not captured";
  }

  const totalSeconds = Math.floor(
    (close - open) / 1000,
  );

  const days = Math.floor(totalSeconds / 86400);
  const hours = Math.floor(
    (totalSeconds % 86400) / 3600,
  );
  const minutes = Math.floor(
    (totalSeconds % 3600) / 60,
  );
  const seconds = totalSeconds % 60;

  if (days > 0) {
    return `${days}d ${hours}h ${minutes}m ${seconds}s`;
  }

  if (hours > 0) {
    return `${hours}h ${minutes}m ${seconds}s`;
  }

  return `${minutes}m ${seconds}s`;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return (
    value !== null &&
    typeof value === "object" &&
    !Array.isArray(value)
  );
}

function readPath(
  root: unknown,
  path: string,
): unknown {
  if (
    root === null ||
    root === undefined ||
    typeof root !== "object"
  ) {
    return undefined;
  }

  let current: unknown = root;

  for (const part of path.split(".")) {
    if (
      current === null ||
      current === undefined ||
      typeof current !== "object"
    ) {
      return undefined;
    }

    current = (
      current as Record<string, unknown>
    )[part];
  }

  return current;
}

function readFirst(
  roots: readonly unknown[],
  paths: readonly string[],
): unknown {
  for (const root of roots) {
    for (const path of paths) {
      const value = readPath(root, path);

      if (hasValue(value)) {
        return value;
      }
    }
  }

  return undefined;
}

function readPathWithPresence(
  root: unknown,
  path: string,
): { found: boolean; value: unknown } {
  if (
    root === null ||
    root === undefined ||
    typeof root !== "object"
  ) {
    return { found: false, value: undefined };
  }

  let current: unknown = root;

  for (const part of path.split(".")) {
    if (
      current === null ||
      current === undefined ||
      typeof current !== "object"
    ) {
      return { found: false, value: undefined };
    }

    const object = current as Record<string, unknown>;

    if (!Object.prototype.hasOwnProperty.call(object, part)) {
      return { found: false, value: undefined };
    }

    current = object[part];
  }

  return { found: true, value: current };
}

function Section({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-200 px-6 py-4">
        <h2 className="text-sm font-semibold uppercase tracking-[0.14em] text-slate-500">
          {title}
        </h2>
      </div>

      <div className="px-6 py-5">
        {children}
      </div>
    </section>
  );
}

function Field({
  label,
  value,
  mono = false,
  formatter,
}: {
  label: string;
  value: unknown;
  mono?: boolean;
  formatter?: (value: unknown) => string;
}) {
  const shown = formatter
    ? formatter(value)
    : fieldDisplayValue(value, label);

  const missing = !hasValue(value);

  return (
    <div className="min-w-0 rounded-xl border border-slate-200 bg-slate-50/60 p-4">
      <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400">
        {label}
      </div>

      <div
        className={`mt-2 break-words text-sm ${
          missing
            ? "italic text-slate-400"
            : "text-slate-900"
        } ${
          mono ? "font-mono text-xs" : ""
        }`}
      >
        {shown}
      </div>
    </div>
  );
}

function JsonViewer({
  value,
}: {
  value: unknown;
}) {
  if (value === null || value === undefined) {
    return (
      <div className="text-sm text-slate-500">
        No payload available.
      </div>
    );
  }

  return (
    <pre className="max-h-[520px] overflow-auto rounded-xl border border-slate-200 bg-slate-950 p-5 text-xs leading-6 text-slate-100">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}

function titleForField(field: string): string {
  return (
    FIELD_LABELS[field] ??
    field
      .replace(/_/g, " ")
      .replace(/\b\w/g, (char) => char.toUpperCase())
  );
}

function customSurfaceFromEvidence(
  record: V2EvidenceRegistryDetail,
  canonical: UnknownRecord | null,
  provenance: UnknownRecord | null,
): string | undefined {
  return readFirst(
    [
      canonical,
      canonical?.metadata,
      provenance,
      provenance?.metadata,
      record.metadata,
    ],
    [
      "provider_report_surface",
      "metadata.provider_report_surface",
      "custom_fields.provider_report_surface",
      "sierra_report_surface",
      "metadata.sierra_report_surface",
      "custom_fields.sierra_report_surface",
    ],
  ) as string | undefined;
}

const CUSTOM_PROVIDER_CONTEXT_FIELDS = [
  "provider",
  "platform",
  "account_id",
  "account_name",
  "environment",
  "currency",
  "broker",
  "server_name",
  "source",
  "provenance_level",
  "native_identifiers",
  "evidence_hash",
  "synchronization",
] as const;

function customEvidenceSections(
  record: V2EvidenceRegistryDetail,
  canonical: UnknownRecord | null,
  provenance: UnknownRecord | null,
): readonly EvidenceDetailSection[] {
  const surface = String(
    customSurfaceFromEvidence(record, canonical, provenance) ?? "",
  ).trim().toLowerCase();
  if (surface === "account_statistics") {
    return [
      {
        title: "Account Statistics",
        fields: [
          "record_type",
          "sierra_report_surface",
          "symbol_scope",
          "account_scope",
          "row_role",
          "symbol",
          "account_id",
          "currency",
          "daily_pnl",
          "open_pnl",
          "net_pnl",
          "profit",
          "num_trades",
          "total_flat_to_flat_trades",
          "total_quantity_filled",
          "provider_reference",
        ],
      },
      {
        title: "Provider Context & Provenance",
        fields: CUSTOM_PROVIDER_CONTEXT_FIELDS,
      },
    ];
  }

  if (surface === "trade_statistics_for_charts") {
    const rowRole = String(
      canonicalFieldValue(
        "row_role",
        record,
        canonical,
        provenance,
      ) ?? "",
    ).trim().toUpperCase();

    const detailFields = [
      "record_type",
      "sierra_report_surface",
      "symbol_scope",
      "account_scope",
      "row_role",
      "symbol",
      "chart",
      "account_id",
      "currency",
      "daily_pnl",
      "open_pnl",
      "open_quantity",
      "open_avg_price",
      "total_fills_daily",
      "runup",
      "drawdown",
      "closed_pnl",
      "daily_net_pnl",
      "last_trade_pnl",
      "last_price_used",
      "order_fills_start_datetime",
      "provider_reference",
    ];

    const totalsFields = [
      "record_type",
      "sierra_report_surface",
      "symbol_scope",
      "account_scope",
      "row_role",
      "account_id",
      "currency",
      "daily_pnl",
      "open_pnl",
      "closed_pnl",
      "daily_net_pnl",
      "provider_reference",
    ];

    return [
      ...(rowRole === "TOTALS"
        ? [
            {
              title: "Trade Statistics for Charts — Aggregate Totals",
              fields: totalsFields,
            },
          ]
        : [
            {
              title: "Trade Statistics for Charts",
              fields: detailFields,
            },
          ]),
      {
        title: "Provider Context & Provenance",
        fields: CUSTOM_PROVIDER_CONTEXT_FIELDS,
      },
    ];
  }

  return [
    {
      title: "Custom Evidence",
      fields: [
        "record_type",
        "provider_report_surface",
        "sierra_report_surface",
        "report_id",
        "report_definition",
        "product",
        "coverage_status",
        "supported",
        "statement_categories",
        "provider_reference",
        "reason",
      ],
    },
    {
      title: "Provider Context & Provenance",
      fields: CUSTOM_PROVIDER_CONTEXT_FIELDS,
    },
  ];
}

function detailSectionsFor(
  evidenceType: string,
): readonly EvidenceDetailSection[] {
  return (
    EVIDENCE_DETAIL_CONTRACTS[evidenceType] ?? [
      {
        title: "Details",
        fields: [],
      },
      {
        title: "Provenance",
        fields: [
          "provider",
          "platform",
          "source",
          "provenance_level",
          "native_identifiers",
          "evidence_hash",
          "synchronization",
        ],
      },
    ]
  );
}

function isInstitutionalSourceEvidence(
  record: V2EvidenceRegistryDetail,
  evidenceType: string,
  canonical: UnknownRecord | null,
  provenance: UnknownRecord | null,
): boolean {
  const roots: unknown[] = [
    record.metadata,
    canonical,
    canonical?.metadata,
    canonical?.custom_fields,
    provenance,
    provenance?.metadata,
  ];
  const adapterFamily = String(
    readFirst(roots, [
      "source_adapter_family",
      "dispatch_family",
      "metadata.source_adapter_family",
      "metadata.dispatch_family",
    ]) ?? "",
  ).trim().toUpperCase();
  const acquisitionType = String(
    readFirst(roots, [
      "acquisition_type",
      "metadata.acquisition_type",
    ]) ?? "",
  ).trim().toUpperCase();

  return (
    adapterFamily === "INSTITUTIONAL_SOURCE_ADAPTER" ||
    acquisitionType.startsWith("INSTITUTIONAL_SOURCE") ||
    evidenceType.trim().toUpperCase() === "INSTITUTIONAL_SOURCE_RECORD"
  );
}

function environmentStateFromValue(raw: unknown): string | null {
  const token = String(raw ?? "")
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");

  if (["PRODUCTION", "PROD", "PROD_LIVE", "LIVE", "REAL"].includes(token)) {
    return "LIVE";
  }
  if ([
    "DEMO", "PAPER", "PAPER_TRADING", "DEMO_TRADING", "TEST", "TESTING",
    "QA", "QUALITY_ASSURANCE", "INTEGRATION_TEST", "SIT", "FIT", "UAT",
    "SANDBOX", "STAGE", "STAGING", "PREPROD", "PRE_PROD", "DEVELOPMENT",
    "DEV", "LOCAL_DEV", "SIM", "SIMULATED", "SIMULATION",
  ].includes(token)) {
    return "DEMO";
  }
  return null;
}

function institutionalEnvironmentState(
  record: V2EvidenceRegistryDetail,
  canonical: UnknownRecord | null,
  provenance: UnknownRecord | null,
): string | null {
  const roots: unknown[] = [
    record,
    record.metadata,
    canonical,
    canonical?.metadata,
    canonical?.custom_fields,
    provenance,
    provenance?.metadata,
  ];
  // Prefer explicit source deployment labels across every payload root before
  // consulting generic `environment` or account-state fields. Registry
  // metadata may say `institutional`, which is not the source's deployment
  // environment and must not mask a source-native TEST/DEMO/LIVE label.
  const sourceSpecificPaths = [
    "source_identity.environment",
    "institutional_source_environment",
    "institutional_source_environment_label",
    "source_environment",
    "source_environment_label",
    "source_metric.source_environment",
    "source_metric.source_environment_label",
    "source_metric.source_native_payload.source_environment_label",
    "source_metric.source_native_payload.source_identity.environment",
    "institutional_source_raw_payload.source_identity.environment",
    "institutional_source_raw_payload.environment",
    "source_native_payload.source_identity.environment",
    "source_native_payload.environment",
    "metadata.institutional_source_environment",
    "metadata.institutional_source_environment_label",
    "metadata.source_environment",
    "metadata.source_environment_label",
    "metadata.source_metric.source_environment",
    "metadata.source_metric.source_environment_label",
    "metadata.source_metric.source_native_payload.source_environment_label",
    "metadata.source_metric.source_native_payload.source_identity.environment",
    "metadata.institutional_source_raw_payload.source_identity.environment",
    "custom_fields.institutional_source_environment",
    "custom_fields.institutional_source_environment_label",
    "custom_fields.source_environment",
    "custom_fields.source_metric.source_environment",
    "custom_fields.source_metric.source_environment_label",
    "custom_fields.source_metric.source_native_payload.source_identity.environment",
  ];
  for (const path of sourceSpecificPaths) {
    for (const root of roots) {
      const candidate = readPath(root, path);
      const normalized = environmentStateFromValue(candidate);
      if (normalized) return normalized;
    }
  }

  // Backward-compatible fallback for non-IEC records whose canonical contract
  // uses a direct environment value. Generic INSTITUTIONAL account state is
  // deliberately not normalized to LIVE or DEMO.
  const genericPaths = [
    "environment",
    "metadata.environment",
    "custom_fields.environment",
    "provider.environment",
    "provider.account_environment",
  ];
  for (const path of genericPaths) {
    for (const root of roots) {
      const normalized = environmentStateFromValue(readPath(root, path));
      if (normalized) return normalized;
    }
  }
  return null;
}

function evidenceCurrencyValue(
  record: V2EvidenceRegistryDetail,
  canonical: UnknownRecord | null,
  provenance: UnknownRecord | null,
): unknown {
  const canonicalValue = canonicalFieldValue(
    "currency",
    record,
    canonical,
    provenance,
  );
  if (hasValue(canonicalValue)) {
    return canonicalValue;
  }
  return record.provider.account_currency;
}

function sourceNativeDetailPayload(
  record: V2EvidenceRegistryDetail,
  canonical: UnknownRecord | null,
  provenance: UnknownRecord | null,
): UnknownRecord {
  const roots: unknown[] = [
    canonical,
    canonical?.custom_fields,
    canonical?.metadata,
    canonical?.raw_payload,
    provenance,
    provenance?.metadata,
    record.metadata,
    record,
  ];
  const pick = (paths: readonly string[]) => readFirst(roots, paths);

  const metric = pick([
    "custom_fields.source_metric",
    "source_metric",
    "metadata.source_metric",
    "custom_fields.metric",
  ]);
  const rawPayload = pick([
    "raw_payload",
    "institutional_source_raw_payload",
    "source_native_payload",
    "custom_fields.institutional_source_raw_payload",
    "custom_fields.source_metric.source_native_payload",
    "source_metric.source_native_payload",
    "metadata.institutional_source_raw_payload",
    "metadata.source_native_payload",
  ]);
  const sourceFields = pick([
    "institutional_source_fields",
    "custom_fields.institutional_source_fields",
    "metadata.institutional_source_fields",
    "fields",
  ]);
  const sourceScope = pick([
    "institutional_source_scope",
    "custom_fields.institutional_source_scope",
    "metadata.institutional_source_scope",
    "scope",
    "custom_fields.source_metric.scope",
    "source_metric.scope",
  ]);
  const sourceSystem = pick([
    "institutional_source_system_id",
    "metadata.institutional_source_system_id",
    "source_system_id",
    "metadata.source_system_id",
  ]);
  const sourceRecordType = pick([
    "institutional_source_record_type",
    "metadata.institutional_source_record_type",
    "custom_fields.institutional_source_record_type",
    "record_type",
    "source_record_type",
  ]);
  const sourceRecordId = pick([
    "institutional_source_record_id",
    "metadata.institutional_source_record_id",
    "source_record_id",
    "provider_reference",
  ]);
  const schemaVersion = pick([
    "institutional_source_schema_version",
    "source_schema_version",
    "metadata.institutional_source_schema_version",
    "metadata.source_schema_version",
    "schema_version",
  ]);
  const sourceEnvironment = pick([
    "source_identity.environment",
    "institutional_source_environment",
    "institutional_source_environment_label",
    "source_environment",
    "source_environment_label",
    "source_metric.source_environment",
    "source_metric.source_environment_label",
    "source_metric.source_native_payload.source_identity.environment",
    "source_metric.source_native_payload.source_environment_label",
    "institutional_source_raw_payload.source_identity.environment",
    "institutional_source_raw_payload.environment",
    "source_native_payload.source_identity.environment",
    "source_native_payload.environment",
    "metadata.institutional_source_environment",
    "metadata.institutional_source_environment_label",
    "metadata.source_environment",
    "metadata.source_environment_label",
    "metadata.source_metric.source_environment",
    "metadata.source_metric.source_environment_label",
    "metadata.source_metric.source_native_payload.source_identity.environment",
    "custom_fields.institutional_source_environment",
    "custom_fields.institutional_source_environment_label",
    "custom_fields.source_metric.source_environment",
    "custom_fields.source_metric.source_environment_label",
    "custom_fields.source_metric.source_native_payload.source_identity.environment",
  ]);
  const metricLineage = {
    input_basis: pick([
      "source_metric_input_basis",
      "custom_fields.source_metric.input_basis",
      "source_metric.input_basis",
    ]),
    input_evidence_refs: pick([
      "source_metric_input_evidence_refs",
      "custom_fields.source_metric.input_evidence_refs",
      "source_metric.input_evidence_refs",
    ]),
    source_input_refs: pick([
      "source_metric_source_input_refs",
      "custom_fields.source_metric.source_input_refs",
      "source_metric.source_input_refs",
    ]),
    limitations: pick([
      "source_metric_limitations",
      "custom_fields.source_metric.limitations",
      "source_metric.limitations",
    ]),
  };

  const sourceIdentity: UnknownRecord = {};
  const identityEntries: Array<[string, unknown]> = [
    ["source_system_id", sourceSystem ?? record.provider.provider_name],
    ["native_record_type", sourceRecordType],
    ["native_record_id", sourceRecordId],
    ["schema_version", schemaVersion],
    ["environment", sourceEnvironment],
    ["currency", evidenceCurrencyValue(record, canonical, provenance)],
  ];
  for (const [key, value] of identityEntries) {
    if (value !== undefined && value !== null) sourceIdentity[key] = value;
  }

  const document: UnknownRecord = {
    source_identity: sourceIdentity,
    scope: sourceScope,
    fields: sourceFields,
    raw_payload: rawPayload,
    source_metric: metric,
    metric_lineage: metricLineage,
    registry_metadata: record.metadata,
    canonical_payload: canonical,
    provenance_payload: provenance,
  };
  return Object.fromEntries(
    Object.entries(document).filter(([, value]) => value !== undefined && value !== null),
  );
}

type DynamicDetailEntry = {
  path: string;
  value: unknown;
};

/**
 * Render strict ISO date/time values as readable, timezone-aware timestamps in
 * the user's browser timezone. The underlying Registry/JSON value is untouched.
 */
function formatDynamicDetailValue(value: unknown, timezone: string, locale: string, dateFormat: string): unknown {
  if (typeof value !== "string") {
    return value;
  }

  const text = value.trim();
  const isoDateTime = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?$/i;
  if (isoDateTime.test(text)) {
    return formatTimestamp(text, timezone, locale, dateFormat);
  }

  // Date-only values must not shift a day when displayed in a local timezone.
  const isoDate = /^(\d{4})-(\d{2})-(\d{2})$/;
  const match = text.match(isoDate);
  if (match) {
    return formatWorkspaceDateOnly(text, timezone, locale, dateFormat);
  }

  return value;
}

/**
 * Registry evidence-completeness diagnostics remain available in the complete
 * JSON/audit view. They are intentionally omitted from flattened user-facing
 * detail cards because the same technical block is duplicated under metadata
 * and provenance/metadata.
 */
function isTechnicalCompletenessDetailPath(path: string): boolean {
  const normalized = path
    .toLowerCase()
    .replace(/\[\d+\]/g, "")
    .replace(/[^a-z0-9]+/g, "_");
  const hasMetadataContext = normalized.includes("metadata") || normalized.includes("provenance");
  if (!hasMetadataContext) {
    return false;
  }
  if (normalized.includes("evidence_completeness")) {
    return true;
  }
  return /(^|_)(completeness_version|completeness_contract)(_|$)/.test(normalized);
}

function flattenDetailEntries(
  value: unknown,
  preferences: { timezone: string; locale: string; dateFormat: string },
  prefix = "",
  entries: DynamicDetailEntry[] = [],
  depth = 0,
): DynamicDetailEntry[] {
  if (value === null || value === undefined || value === "") {
    return entries;
  }
  if (depth > 9) {
    entries.push({ path: prefix || "Value", value });
    return entries;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) {
      entries.push({ path: prefix || "Value", value: "[]" });
      return entries;
    }
    const containsStructuredValues = value.some(
      (item) => isRecord(item) || Array.isArray(item),
    );
    if (!containsStructuredValues) {
      entries.push({
        path: prefix || "Value",
        value: value.map((item) => displayValue(formatDynamicDetailValue(item, preferences.timezone, preferences.locale, preferences.dateFormat))).join(", "),
      });
      return entries;
    }
    value.forEach((item, index) => {
      flattenDetailEntries(
        item,
        preferences,
        `${prefix || "Value"}[${index + 1}]`,
        entries,
        depth + 1,
      );
    });
    return entries;
  }
  if (isRecord(value)) {
    const pairs = Object.entries(value);
    if (pairs.length === 0) {
      entries.push({ path: prefix || "Value", value: "{}" });
      return entries;
    }
    for (const [key, child] of pairs) {
      const childPath = prefix ? `${prefix}.${key}` : key;
      flattenDetailEntries(child, preferences, childPath, entries, depth + 1);
    }
    return entries;
  }
  entries.push({ path: prefix || "Value", value });
  return entries;
}

function readableDetailPath(path: string): string {
  return path
    .replace(/\[(\d+)\]/g, " #$1")
    .split(".")
    .map((part) =>
      part
        .replace(/_/g, " ")
        .replace(/\b\w/g, (character) => character.toUpperCase()),
    )
    .join(" / ");
}

function omitNestedDetailKeys(
  value: unknown,
  omittedKeys: ReadonlySet<string>,
  depth = 0,
): unknown {
  if (Array.isArray(value)) {
    return value.map((item) => omitNestedDetailKeys(item, omittedKeys, depth + 1));
  }
  if (!isRecord(value) || depth > 12) {
    return value;
  }
  return Object.fromEntries(
    Object.entries(value)
      .filter(([key]) => !omittedKeys.has(key))
      .map(([key, child]) => [key, omitNestedDetailKeys(child, omittedKeys, depth + 1)]),
  );
}

function DynamicDetailGroup({
  title,
  value,
  emptyMessage = "No non-empty values were returned for this section.",
  omittedKeys = [],
}: {
  title: string;
  value: unknown;
  emptyMessage?: string;
  omittedKeys?: readonly string[];
}) {
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const preferences = { timezone, locale, dateFormat };
  const displayable = omitNestedDetailKeys(value, new Set(omittedKeys));
  const entries = flattenDetailEntries(displayable, preferences).filter(
    (entry) => !isTechnicalCompletenessDetailPath(`${title}.${entry.path}`),
  );

  if (entries.length === 0) {
    return null;
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="mb-3 text-xs font-semibold uppercase tracking-[0.12em] text-slate-500">
        {title}
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {entries.map((entry, index) => {
          const normalizedPath = entry.path.toLowerCase();
          const mono = /(^|[._])(id|key|hash|ref|reference|version|type)$/.test(normalizedPath)
            || normalizedPath.includes("evidence_ref")
            || normalizedPath.includes("record_id")
            || normalizedPath.includes("metric_id")
            || normalizedPath.includes("source_system_id")
            || normalizedPath.includes("source_node_id");
          return (
            <Field
              key={`${entry.path}-${index}`}
              label={readableDetailPath(entry.path)}
              value={formatDynamicDetailValue(entry.value, timezone, locale, dateFormat)}
              mono={mono}
            />
          );
        })}
      </div>
    </div>
  );
}

function InstitutionalSourceDetailSection({
  evidenceType,
  record,
  canonical,
  provenance,
}: {
  evidenceType: string;
  record: V2EvidenceRegistryDetail;
  canonical: UnknownRecord | null;
  provenance: UnknownRecord | null;
}) {
  const sourcePayload = sourceNativeDetailPayload(record, canonical, provenance);
  const roots: unknown[] = [
    sourcePayload,
    record.metadata,
    canonical,
    canonical?.metadata,
    canonical?.custom_fields,
    provenance,
    provenance?.metadata,
    record,
  ];
  const metricKey = readFirst(roots, [
    "source_metric_key",
    "source_metric.metric_key",
    "custom_fields.source_metric.metric_key",
    "metadata.source_metric_key",
  ]);
  const metricValue = readFirst(roots, [
    "source_metric_value",
    "source_metric.value",
    "custom_fields.source_metric.value",
    "metadata.source_metric_value",
  ]);
  const metricUnit = readFirst(roots, [
    "source_metric_unit",
    "source_metric.unit",
    "custom_fields.source_metric.unit",
    "metadata.source_metric_unit",
  ]);
  const nativeType = readFirst(roots, [
    "source_identity.native_record_type",
    "institutional_source_record_type",
    "source_record_type",
    "metadata.institutional_source_record_type",
    "custom_fields.institutional_source_record_type",
    "record_type",
  ]) ?? (evidenceType.trim().toUpperCase() === "SOURCE_METRIC" ? "SOURCE_METRIC" : undefined);
  const nativeId = readFirst(roots, [
    "source_identity.native_record_id",
    "institutional_source_record_id",
    "source_record_id",
    "source_metric.source_metric_id",
    "source_metric.source_metric_id",
    "custom_fields.source_metric.source_metric_id",
    "provider_reference",
  ]);
  const environment = institutionalEnvironmentState(record, canonical, provenance)
    ?? environmentStateFromValue(readPath(sourcePayload, "source_identity.environment"));
  const isMetric = evidenceType.trim().toUpperCase() === "SOURCE_METRIC";

  const canonicalInternal = omitNestedDetailKeys(canonical, new Set([
    "institutional_source_fields",
    "institutional_source_raw_payload",
    "source_native_payload",
    "source_metric",
  ]));
  const sourceMetric = isRecord(sourcePayload.source_metric)
    ? omitNestedDetailKeys(sourcePayload.source_metric, new Set(["source_native_payload"]))
    : sourcePayload.source_metric;

  return (
    <Section title="Details">
      <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
        <Field label="Native Record Type / Metric Type" value={nativeType} />
        <Field label="Native Record / Metric ID" value={nativeId ?? readFirst([record], ["provider_reference"])} mono />
        <Field label="Environment" value={environment} />
        <Field label="Currency" value={evidenceCurrencyValue(record, canonical, provenance)} />
        {isMetric && (
          <>
            <Field label="Source Metric Key" value={metricKey} mono />
            <Field label="Source Metric Value" value={metricValue} />
            <Field label="Source Metric Unit" value={metricUnit} />
          </>
        )}
      </div>

      <div className="mt-6 space-y-4">
        <DynamicDetailGroup
          title="Source Identity and Scope"
          value={{
            source_identity: sourcePayload.source_identity,
            scope: sourcePayload.scope,
          }}
        />
        {sourcePayload.fields !== undefined && sourcePayload.fields !== null && (
          <DynamicDetailGroup title="Source Field Projection" value={sourcePayload.fields} />
        )}
        {sourcePayload.raw_payload !== undefined && sourcePayload.raw_payload !== null && (
          <DynamicDetailGroup title="Complete Source-Native Payload Fields" value={sourcePayload.raw_payload} />
        )}
        {isMetric && sourceMetric !== undefined && sourceMetric !== null && (
          <DynamicDetailGroup title="Source-Reported Metric and Methodology" value={sourceMetric} />
        )}
        {sourcePayload.metric_lineage !== undefined && sourcePayload.metric_lineage !== null && (
          <DynamicDetailGroup title="Metric Input Lineage and Limitations" value={sourcePayload.metric_lineage} />
        )}
        {canonicalInternal !== undefined && canonicalInternal !== null && (
          <DynamicDetailGroup
            title="TTL Canonical, Normalized and Internal Fields"
            value={canonicalInternal}
          />
        )}
        {record.metadata !== undefined && record.metadata !== null && (
          <DynamicDetailGroup title="Registry, Acquisition and Synchronization Metadata" value={record.metadata} />
        )}
        {provenance !== undefined && provenance !== null && (
          <DynamicDetailGroup title="Provenance, Integrity and Computed Quality Details" value={provenance} />
        )}
      </div>

      <details className="mt-5 rounded-xl border border-slate-200 bg-slate-50/60 p-4">
        <summary className="cursor-pointer text-xs font-semibold uppercase tracking-[0.12em] text-slate-600">
          Complete registered source document (JSON)
        </summary>
        <p className="mb-3 mt-3 text-xs leading-5 text-slate-500">
          Exact structured Registry response used for this view. This preserves the full payload, including nested fields that are not repeated as individual summary cards.
        </p>
        <JsonViewer value={sourcePayload} />
      </details>
    </Section>
  );
}
function canonicalFieldValue(
  field: string,
  record: V2EvidenceRegistryDetail,
  canonical: UnknownRecord | null,
  provenance: UnknownRecord | null,
): unknown {
  const roots: unknown[] = [
    canonical,
    canonical?.identity,
    canonical?.provider,
    canonical?.instrument,
    canonical?.execution,
    canonical?.timing,
    canonical?.financial,
    canonical?.trading,
    canonical?.metadata,
    provenance,
    provenance?.metadata,
    record.provider,
    record.metadata,
    record,
  ];

  const aliases: Record<
    string,
    readonly string[]
  > = {
    gateway_id: [
      "gateway_id",
      "identity.gateway_id",
    ],
    gateway_name: [
      "gateway_name",
      "identity.gateway_name",
    ],
    gateway_type: [
      "gateway_type",
      "identity.gateway_type",
      "metadata.gateway_type",
      "provider.gateway_type",
    ],
    gateway_version: [
      "gateway_version",
      "identity.gateway_version",
      "metadata.gateway_version",
    ],
    vendor: [
      "vendor",
      "gateway.vendor",
    ],
    host: [
      "host",
      "endpoint.host",
      "gateway.host",
    ],
    port: [
      "port",
      "endpoint.port",
      "gateway.port",
    ],
    protocol: [
      "protocol",
      "endpoint.protocol",
      "gateway.protocol",
    ],
    transport: [
      "transport",
      "endpoint.transport",
      "gateway.transport",
    ],
    endpoint_url: [
      "endpoint_url",
      "endpoint.endpoint_url",
    ],
    secure_connection: [
      "secure_connection",
      "gateway.secure_connection",
    ],
    implementation: [
      "implementation",
      "gateway.implementation",
    ],
    connection_status: [
      "connection_status",
      "connection.status",
      "status",
    ],
    connected: [
      "connected",
      "gateway.connected",
      "session.connected",
    ],
    connected_at: [
      "connected_at",
      "gateway.connected_at",
      "connection.established_at",
    ],
    disconnected_at: [
      "disconnected_at",
      "gateway.disconnected_at",
      "connection.closed_at",
    ],
    last_heartbeat: [
      "last_heartbeat",
      "gateway.last_heartbeat",
      "session.last_heartbeat",
    ],
    session_id: [
      "session_id",
      "identity.session_id",
      "session.session_id",
    ],
    gateway_account_id: [
      "gateway_account_id",
      "account.gateway_account_id",
    ],
    session_status: [
      "session_status",
      "session.session_status",
      "state",
    ],
    expiration_time: [
      "expiration_time",
      "session.expiration_time",
    ],
    authenticated: [
      "authenticated",
      "session.authenticated",
      "authentication.authenticated",
    ],
    heartbeat_interval_seconds: [
      "heartbeat_interval_seconds",
      "session.heartbeat_interval_seconds",
    ],
    reconnect_count: [
      "reconnect_count",
      "session.reconnect_count",
    ],
    remote_address: [
      "remote_address",
      "session.remote_address",
    ],
    local_address: [
      "local_address",
      "session.local_address",
    ],
    authentication_id: [
      "authentication_id",
      "authentication.authentication_id",
    ],
    authentication_method: [
      "authentication_method",
      "authentication.authentication_method",
    ],
    organization: [
      "organization",
      "authentication.organization",
      "organization_name",
    ],
    api_key_present: [
      "api_key_present",
    ],
    certificate_present: [
      "certificate_present",
    ],
    token_present: [
      "token_present",
    ],
    token_expiration: [
      "token_expiration",
    ],
    permissions: [
      "permissions",
      "metadata.permissions",
      "custom_fields.permissions",
    ],
    endpoint_id: [
      "endpoint_id",
      "endpoint.endpoint_id",
    ],
    endpoint_name: [
      "endpoint_name",
      "endpoint.endpoint_name",
    ],
    secure: [
      "secure",
      "endpoint.secure",
    ],
    available: [
      "available",
      "endpoint.available",
    ],
    latency_ms: [
      "latency_ms",
      "endpoint.latency_ms",
    ],
    timeout_seconds: [
      "timeout_seconds",
      "endpoint.timeout_seconds",
    ],
    rate_limit: [
      "rate_limit",
      "endpoint.rate_limit",
    ],
    connection_id: [
      "connection_id",
      "connection.connection_id",
    ],
    provider_connection_id: [
      "provider_connection_id",
      "connection.provider_connection_id",
    ],
    established_at: [
      "established_at",
      "connection.established_at",
    ],
    remote_ip: [
      "remote_ip",
      "connection.remote_ip",
    ],
    remote_port: [
      "remote_port",
      "connection.remote_port",
    ],
    local_ip: [
      "local_ip",
      "connection.local_ip",
    ],
    local_port: [
      "local_port",
      "connection.local_port",
    ],
    bytes_sent: [
      "bytes_sent",
      "connection.bytes_sent",
    ],
    bytes_received: [
      "bytes_received",
      "connection.bytes_received",
    ],
    reconnect_attempts: [
      "reconnect_attempts",
      "connection.reconnect_attempts",
    ],
    encrypted: [
      "encrypted",
      "connection.encrypted",
    ],
    compression_enabled: [
      "compression_enabled",
      "connection.compression_enabled",
    ],
    instrument_id: [
      "instrument_id",
      "instrument.instrument_id",
    ],
    security_id: [
      "security_id",
      "instrument.security_id",
    ],
    symbol_description: [
      "symbol_description",
      "instrument.symbol_description",
      "description",
    ],
    base_currency: [
      "base_currency",
      "instrument.base_currency",
    ],
    quote_currency: [
      "quote_currency",
      "instrument.quote_currency",
    ],
    minimum_quantity: [
      "minimum_quantity",
      "instrument.minimum_quantity",
    ],
    maximum_quantity: [
      "maximum_quantity",
      "instrument.maximum_quantity",
    ],
    quantity_increment: [
      "quantity_increment",
      "instrument.quantity_increment",
    ],
    market_data_id: [
      "market_data_id",
      "market_data.market_data_id",
    ],
    open_price: [
      "open_price",
      "trading.open_price",
      "trading.average_price",
      "metadata.open_price",
      "metadata.average_price",
      "execution.entry_price",
      "market_data.open_price",
    ],
    current_price: [
      "current_price",
      "trading.current_price",
      "financial.current_price",
      "metadata.current_price",
      "metadata.last_price",
      "metadata.last_market_price",
      "metadata.last_price_used",
      "custom_fields.current_price",
      "custom_fields.last_market_price",
      "custom_fields.last_price_used",
      "market_data.last",
    ],
    market_value: [
      "market_value",
      "trading.market_value",
      "value",
      "metadata.market_value",
    ],
    exposure: [
      "exposure",
      "market_value",
      "trading.market_value",
      "value",
    ],
    high_price: [
      "high_price",
      "market_data.high_price",
    ],
    low_price: [
      "low_price",
      "market_data.low_price",
    ],
    close_price: [
      "close_price",
      "market_data.close_price",
    ],
    open_interest: [
      "open_interest",
      "market_data.open_interest",
    ],
    market_timestamp: [
      "market_timestamp",
      "market_data.market_timestamp",
    ],
    quote_id: [
      "quote_id",
      "quote.quote_id",
    ],
    bid_price: [
      "bid_price",
      "quote.bid_price",
    ],
    ask_price: [
      "ask_price",
      "quote.ask_price",
    ],
    quote_timestamp: [
      "quote_timestamp",
      "quote.quote_timestamp",
    ],
    executable: [
      "executable",
      "quote.executable",
    ],
    trade_id: [
      "trading.trade_id",
      "trade_id",
      "metadata.trade_id",
    ],
    broker_trade_id: [
      "trading.broker_trade_id",
      "broker_trade_id",
    ],
    trade_reference: [
      "trading.trade_reference",
      "trade_reference",
    ],
    executed_at: [
      "timing.executed_at",
      "executed_at",
      "metadata.executed_at",
      "custom_fields.executed_at",
    ],
    quote_quantity: [
      "quote_quantity",
      "metadata.quote_quantity",
      "custom_fields.quote_quantity",
    ],
    commission_asset: [
      "commission_asset",
      "metadata.commission_asset",
      "custom_fields.commission_asset",
    ],
    role: [
      "role",
      "metadata.role",
      "custom_fields.role",
    ],
    parent_trade_id: [
      "trading.parent_trade_id",
      "parent_trade_id",
    ],
    trade_status: [
      "trading.trade_status",
      "trade_status",
      "metadata.trade_status",
    ],
    side: [
      "custom_fields.side",
      "metadata.side",
      "side",
      "trading.side",
      "execution.side",
      "metadata.buy_sell",
      "custom_fields.buy_sell",
    ],
    opened_at: [
      "timing.opened_at",
      "opened_at",
      "trading.opened_at",
      "metadata.opened_at",
    ],
    closed_at: [
      "timing.closed_at",
      "closed_at",
      "trading.closed_at",
    ],
    duration: [
      "duration",
      "trade_duration",
      "metadata.duration",
      "metadata.trade_duration",
      "custom_fields.duration",
      "custom_fields.trade_duration",
    ],
    symbol: [
      "instrument.symbol",
      "symbol",
      "trading.symbol",
      "metadata.symbol",
      "custom_fields.symbol",
    ],
    asset_class: [
      "instrument.asset_class",
      "asset_class",
    ],
    exchange: [
      "instrument.exchange",
      "exchange",
    ],
    market: [
      "instrument.market",
      "market",
    ],
    contract_size: [
      "instrument.contract_size",
      "trading.contract_size",
      "contract_size",
      "metadata.contract_size",
      "custom_fields.contract_size",
    ],
    point_size: [
      "instrument.point_size",
      "trading.point_size",
      "point_size",
      "metadata.point_size",
      "custom_fields.point_size",
    ],
    entry_price: [
      "execution.entry_price",
      "trading.entry_price",
      "entry_price",
    ],
    exit_price: [
      "execution.exit_price",
      "trading.exit_price",
      "exit_price",
    ],
    average_entry_price: [
      "trading.average_entry_price",
      "average_entry_price",
    ],
    average_exit_price: [
      "trading.average_exit_price",
      "average_exit_price",
    ],
    volume: [
      "trading.volume",
      "trading.quantity",
      "volume",
      "quantity",
    ],
    entry_execution: [
      "trading.entry_execution_id",
      "entry_execution_id",
      "execution.entry_execution_id",
      "execution.execution_id",
      "provider.original_execution_id",
    ],
    exit_execution: [
      "trading.exit_execution_id",
      "exit_execution_id",
      "execution.exit_execution_id",
    ],
    position_status: [
      "custom_fields.position_status",
      "metadata.position_status",
      "position_status",
      "trading.position_status",
    ],
    margin_used: [
      "trading.margin_used",
      "financial.used_margin",
      "financial.margin_used",
      "margin_used",
      "metadata.margin_used",
      "metadata.used_margin",
    ],
    order_id: [
      "execution.order_id",
      "trading.order_id",
      "provider.original_order_id",
      "order_id",
    ],
    position_id: [
      "execution.position_id",
      "trading.position_id",
      "provider.original_position_id",
      "position_id",
    ],
    deal_id: [
      "execution.deal_id",
      "trading.deal_id",
      "provider.original_deal_id",
      "deal_id",
    ],
    realized_pnl: [
      "trading.realized_pnl",
      "financial.realized_pnl",
      "financial.realized_profit",
      "financial.profit",
      "realized_profit",
      "metadata.realized_pnl",
      "metadata.realized_profit",
      "realized_pnl",
      "metadata.closed_trade_profit_loss",
      "custom_fields.closed_trade_profit_loss",
    ],
    gross_pnl: [
      "trading.gross_pnl",
      "financial.gross_pnl",
      "gross_pnl",
    ],
    net_pnl: [
      "trading.net_pnl",
      "financial.net_pnl",
      "financial.profit",
      "net_pnl",
      "net_profit_loss",
      "metadata.net_pnl",
      "metadata.net_profit_loss",
      "custom_fields.net_pnl",
      "custom_fields.net_profit_loss",
    ],
    commission: [
      "trading.commission",
      "financial.commission",
      "commission",
      "total_commissions",
      "metadata.commission",
      "custom_fields.commission",
      "custom_fields.total_commissions",
    ],
    fees: [
      "trading.fees",
      "financial.fees",
      "fees",
    ],
    swap: [
      "trading.swap",
      "financial.swap",
      "swap",
    ],
    slippage: [
      "trading.slippage",
      "financial.slippage",
      "slippage",
    ],
    strategy_id: [
      "trading.strategy_id",
      "strategy_id",
    ],
    strategy_name: [
      "trading.strategy_name",
      "strategy_name",
    ],
    client_order_id: [
      "trading.client_order_id",
      "client_order_id",
    ],
    parent_order_id: [
      "trading.parent_order_id",
      "parent_order_id",
    ],
    order_type: [
      "trading.order_type",
      "order_type",
    ],
    quantity: [
      "custom_fields.quantity",
      "custom_fields.position_quantity",
      "metadata.quantity",
      "metadata.position_quantity",
      "quantity",
      "trading.quantity",
      "trading.volume",
      "volume",
    ],
    filled_quantity: [
      "trading.filled_quantity",
      "filled_quantity",
    ],
    remaining_quantity: [
      "trading.remaining_quantity",
      "remaining_quantity",
      "metadata.remaining_quantity",
      "custom_fields.remaining_quantity",
    ],
    average_fill_price: [
      "trading.average_fill_price",
      "average_fill_price",
      "metadata.average_fill_price",
      "custom_fields.average_fill_price",
      "metadata.fill_price",
      "custom_fields.fill_price",
    ],
    limit_price: [
      "trading.limit_price",
      "limit_price",
      "metadata.limit_price",
      "custom_fields.limit_price",
      "custom_fields.price",
    ],
    stop_price: [
      "trading.stop_price",
      "stop_price",
      "metadata.stop_price",
      "custom_fields.stop_price",
      "custom_fields.price",
    ],
    time_in_force: [
      "trading.time_in_force",
      "time_in_force",
    ],
    status: [
      "trading.status",
      "status",
      "metadata.status",
    ],
    created_at: [
      "timing.created_at",
      "created_at",
    ],
    updated_at: [
      "timing.modified_at",
      "timing.updated_at",
      "timing.observed_at",
      "updated_at",
      "observed_at",
    ],
    execution_id: [
      "execution.execution_id",
      "trading.execution_id",
      "provider.original_execution_id",
      "execution_id",
    ],
    execution_price: [
      "execution.price",
      "execution.execution_price",
      "price",
      "metadata.execution_price",
      "custom_fields.execution_price",
      "metadata.fill_price",
      "custom_fields.fill_price",
    ],
    execution_time: [
      "timing.executed_at",
      "execution.executed_at",
      "execution_time",
      "metadata.execution_time",
      "custom_fields.execution_time",
      "metadata.timestamp",
      "custom_fields.timestamp",
    ],
    entry_exit_classification: [
      "trading.entry_exit_classification",
      "execution.entry_exit_classification",
      "entry_exit_classification",
      "metadata.entry_exit_classification",
      "custom_fields.entry_exit_classification",
      "custom_fields.open_close",
    ],
    market_position: [
      "trading.market_position",
      "execution.market_position",
      "market_position",
      "metadata.market_position",
      "custom_fields.market_position",
      "custom_fields.position_quantity",
    ],
    account_id: [
      "provider.broker_account_id",
      "broker_account_id",
      "account_id",
      "metadata.account_id",
      "custom_fields.account_id",
    ],
    account_name: [
      "provider.broker_account_name",
      "broker_account_name",
      "account_name",
      "metadata.account_name",
      "custom_fields.account_name",
    ],
    account_type: [
      "account.account_type",
      "metadata.account_type",
      "account_type",
      "custom_fields.account_type",
    ],
    date_opened: [
      "metadata.date_opened",
      "date_opened",
      "custom_fields.date_opened",
    ],
    date_funded: [
      "metadata.date_funded",
      "date_funded",
      "custom_fields.date_funded",
    ],
    provider: [
      "provider.provider_name",
      "provider_name",
      "provider",
      "metadata.provider_name",
    ],
    platform: [
      "provider.provider_platform",
      "provider_platform",
      "platform",
    ],
    currency: [
      "source_metric_currency",
      "metadata.source_metric_currency",
      "custom_fields.source_metric.currency",
      "source_metric.currency",
      "institutional_source_fields.currency",
      "metadata.institutional_source_fields.currency",
      "custom_fields.institutional_source_fields.currency",
      "institutional_source_raw_payload.currency",
      "metadata.institutional_source_raw_payload.currency",
      "custom_fields.institutional_source_raw_payload.currency",
      "raw_payload.currency",
      "custom_fields.source_metric.source_native_payload.currency",
      "source_metric.source_native_payload.currency",
      "institutional_source_scope.currency",
      "metadata.institutional_source_scope.currency",
      "provider.account_currency",
      "account_currency",
      "currency",
      "currency_display",
      "metadata.currency",
      "metadata.account_currency",
      "custom_fields.currency",
      "custom_fields.account_currency",
      "custom_fields.currency_display",
    ],
    environment: [
      "institutional_source_environment",
      "metadata.institutional_source_environment",
      "custom_fields.institutional_source_environment",
      "source_environment",
      "metadata.source_environment",
      "institutional_source_environment_label",
      "metadata.institutional_source_environment_label",
      "metadata.environment",
      "environment",
      "provider.account_state",
      "account_state",
      "metadata.account_state",
      "custom_fields.environment",
      "custom_fields.account_environment",
    ],
    account_state: [
      "provider.account_state",
      "account_state",
    ],
    trading_enabled: [
      "trading_enabled",
      "metadata.trading_enabled",
      "custom_fields.trading_enabled",
      "can_trade",
    ],
    read_only: [
      "read_only",
      "metadata.read_only",
      "custom_fields.read_only",
    ],
    investor_mode: [
      "investor_mode",
    ],
    leverage: [
      "leverage",
      "trading.leverage",
      "metadata.leverage",
    ],
    margin_mode: [
      "margin_mode",
    ],
    hedging_enabled: [
      "hedging_enabled",
    ],
    netting_enabled: [
      "netting_enabled",
    ],
    provider_account_key: [
      "provider_account_key",
      "metadata.provider_account_key",
    ],
    broker: [
      "broker_name",
      "provider.broker_name",
      "provider.broker_server",
      "broker_server",
    ],
    broker_id: [
      "broker_id",
    ],
    server_name: [
      "provider.broker_server",
      "broker_server",
      "server_name",
      "custom_fields.broker_server",
      "custom_fields.server_name",
      "metadata.broker_server",
      "metadata.server_name",
    ],
    user_id: [
      "user_id",
      "metadata.user_id",
      "custom_fields.user_id",
      "custom_fields.username",
      "custom_fields.source_username",
    ],
    source: [
      "source",
      "metadata.source",
      "provider.source",
      "custom_fields.source",
    ],
    provenance_level: [
      "provenance.provenance_level",
      "provenance_level",
      "metadata.provenance_level",
      "custom_fields.provenance_level",
    ],
    provider_report_surface: [
      "provider_report_surface",
      "metadata.provider_report_surface",
      "custom_fields.provider_report_surface",
    ],
    report_id: [
      "report_id",
      "metadata.report_id",
      "custom_fields.report_id",
    ],
    report_definition: [
      "report_definition",
      "metadata.report_definition",
      "custom_fields.report_definition",
    ],
    product: [
      "product",
      "metadata.product",
      "custom_fields.product",
    ],
    coverage_status: [
      "coverage_status",
      "metadata.coverage_status",
      "custom_fields.coverage_status",
    ],
    supported: [
      "supported",
      "metadata.supported",
      "custom_fields.supported",
    ],
    statement_categories: [
      "statement_categories",
      "metadata.statement_categories",
      "custom_fields.statement_categories",
    ],
    provider_account_id: [
      "provider_account_id",
      "metadata.provider_account_id",
      "custom_fields.provider_account_id",
    ],
    account_number: [
      "account_number",
      "metadata.account_number",
      "custom_fields.account_number",
    ],
    can_trade: [
      "can_trade",
      "metadata.can_trade",
      "custom_fields.can_trade",
    ],
    can_withdraw: [
      "can_withdraw",
      "metadata.can_withdraw",
      "custom_fields.can_withdraw",
    ],
    can_deposit: [
      "can_deposit",
      "metadata.can_deposit",
      "custom_fields.can_deposit",
    ],
    access_rights: [
      "access_rights",
      "metadata.access_rights",
      "custom_fields.access_rights",
    ],
    brokered: [
      "brokered",
      "metadata.brokered",
      "custom_fields.brokered",
    ],
    require_self_trade_prevention: [
      "require_self_trade_prevention",
      "metadata.require_self_trade_prevention",
      "custom_fields.require_self_trade_prevention",
    ],
    prevent_sor: [
      "prevent_sor",
      "metadata.prevent_sor",
      "custom_fields.prevent_sor",
    ],
    maker_commission: [
      "maker_commission",
      "metadata.maker_commission",
      "custom_fields.maker_commission",
    ],
    taker_commission: [
      "taker_commission",
      "metadata.taker_commission",
      "custom_fields.taker_commission",
    ],
    buyer_commission: [
      "buyer_commission",
      "metadata.buyer_commission",
      "custom_fields.buyer_commission",
    ],
    seller_commission: [
      "seller_commission",
      "metadata.seller_commission",
      "custom_fields.seller_commission",
    ],
    commission_rates: [
      "commission_rates",
      "metadata.commission_rates",
      "custom_fields.commission_rates",
    ],
    balance_asset: [
      "balance_asset",
      "asset",
      "metadata.balance_asset",
      "custom_fields.balance_asset",
      "custom_fields.asset",
    ],
    free: [
      "free",
      "metadata.free",
      "custom_fields.free",
    ],
    locked: [
      "locked",
      "metadata.locked",
      "custom_fields.locked",
    ],
    funds_in_order: [
      "funds_in_order",
      "metadata.funds_in_order",
      "custom_fields.funds_in_order",
    ],
    reason: [
      "reason",
      "metadata.reason",
      "custom_fields.reason",
    ],
    native_identifiers: [
      "provider.original_ticket_id",
      "provider.original_order_id",
      "provider.original_execution_id",
      "provider.original_deal_id",
      "provider.original_position_id",
      "metadata.native_identifiers",
      "custom_fields.native_identifiers",
      "metadata.internal_order_id",
      "metadata.service_order_id",
      "metadata.fill_execution_service_id",
      "custom_fields.internal_order_id",
      "custom_fields.service_order_id",
      "custom_fields.fill_execution_service_id",
    ],
    evidence_hash: [
      "evidence_hash",
      "metadata.evidence_hash",
      "provenance.evidence_hash",
    ],
    synchronization: [
      "metadata.synchronization",
      "synchronization_batch",
      "synchronization_session",
    ],
    timestamp: [
      "timing.observed_at",
      "timing.executed_at",
      "timing.created_at",
      "metadata.observed_at",
      "metadata.timestamp",
      "metadata.performance_timestamp",
      "metadata.report_generated_at",
      "custom_fields.performance_timestamp",
      "custom_fields.equity_snapshot_timestamp",
      "custom_fields.report_generated_at",
      "performance_timestamp",
      "equity_snapshot_timestamp",
      "report_generated_at",
      "observed_at",
      "metadata.timestamp",
      "timestamp",
    ],
    balance: [
      "financial.balance",
      "financial.current_balance",
      "financial.cash",
      "current_balance",
      "cash_balance",
      "balance",
      "metadata.balance",
      "custom_fields.balance",
      "metadata.account_balance",
      "custom_fields.account_balance",
    ],
    cash: [
      "financial.cash",
      "cash",
      "metadata.cash",
      "metadata.cash_balance",
      "custom_fields.cash",
      "custom_fields.cash_balance",
      "custom_fields.account_balance",
    ],
    available_cash: [
      "financial.available_cash",
      "available_cash",
    ],
    deposits: [
      "financial.deposits",
      "deposits",
    ],
    withdrawals: [
      "financial.withdrawals",
      "withdrawals",
    ],
    equity: [
      "financial.equity",
      "financial.current_equity",
      "current_equity",
      "account_value",
      "equity",
    ],
    unrealized_pnl: [
      "financial.unrealized_pnl",
      "financial.unrealized_profit",
      "financial.floating_profit",
      "trading.unrealized_pnl",
      "unrealized_profit",
      "floating_profit",
      "metadata.unrealized_pnl",
      "metadata.unrealized_profit",
      "unrealized_pnl",
    ],
    used_margin: [
      "financial.used_margin",
      "used_margin",
    ],
    free_margin: [
      "financial.free_margin",
      "free_margin",
    ],
    margin_level: [
      "financial.margin_level",
      "margin_level",
    ],
    maintenance_margin: [
      "financial.maintenance_margin",
      "maintenance_margin",
    ],
    initial_margin: [
      "financial.initial_margin",
      "initial_margin",
    ],
    intraday_margin: [
      "financial.intraday_margin",
      "intraday_margin",
    ],
    position_margin: [
      "financial.position_margin",
      "position_margin",
    ],
    buying_power: [
      "financial.buying_power",
      "buying_power",
    ],
    excess_initial_margin: [
      "financial.excess_initial_margin",
      "excess_initial_margin",
    ],
    excess_maintenance_margin: [
      "financial.excess_maintenance_margin",
      "excess_maintenance_margin",
    ],
    available_margin: [
      "financial.available_margin",
      "available_margin",
    ],
    available_equity: [
      "financial.available_equity",
      "available_equity",
    ],
    maximum_position_value: [
      "financial.maximum_position_value",
      "maximum_position_value",
    ],
    available_risk: [
      "financial.available_risk",
      "available_risk",
    ],
    symbol_id: [
      "instrument.symbol_id",
      "symbol_id",
    ],
    canonical_instrument: [
      "instrument.canonical_instrument",
      "canonical_instrument",
    ],
    display_name: [
      "instrument.display_name",
      "display_name",
    ],
    margin_currency: [
      "instrument.margin_currency",
      "margin_currency",
    ],
    tick_size: [
      "instrument.tick_size",
      "tick_size",
    ],
    tick_value: [
      "instrument.tick_value",
      "tick_value",
    ],
    price_precision: [
      "instrument.price_precision",
      "price_precision",
    ],
    trading_status: [
      "instrument.trading_status",
      "trading_status",
    ],
    expiration_date: [
      "instrument.expiration_date",
      "expiration_date",
    ],
    provider_identifier: [
      "instrument.provider_identifier",
      "provider_identifier",
    ],
    price: [
      "execution.price",
      "price",
    ],
    price_type: [
      "execution.price_type",
      "price_type",
    ],
    bid: [
      "execution.bid",
      "bid",
    ],
    ask: [
      "execution.ask",
      "ask",
    ],
    spread: [
      "execution.spread",
      "spread",
    ],
    bid_size: [
      "execution.bid_size",
      "bid_size",
    ],
    ask_size: [
      "execution.ask_size",
      "ask_size",
    ],
    open: [
      "execution.open",
      "open",
    ],
    high: [
      "execution.high",
      "high",
    ],
    low: [
      "execution.low",
      "low",
    ],
    close: [
      "execution.close",
      "close",
    ],
    last: [
      "execution.last",
      "last",
    ],
    bar_interval: [
      "execution.bar_interval",
      "bar_interval",
    ],
    period: [
      "history.period",
      "period",
      "metadata.period",
      "custom_fields.period",
    ],
    from_time: [
      "timing.from_time",
      "from_time",
    ],
    to_time: [
      "timing.to_time",
      "to_time",
    ],
    history_status: [
      "metadata.history_status",
      "history_status",
    ],
    total_orders: [
      "history.total_orders",
      "total_orders",
    ],
    total_executions: [
      "history.total_executions",
      "total_executions",
    ],
    total_trades: [
      "history.total_trades",
      "total_trades",
    ],
    total_deals: [
      "history.total_deals",
      "total_deals",
    ],
    total_positions: [
      "history.total_positions",
      "total_positions",
    ],
    record_type: [
      "record_type",
      "metadata.record_type",
      "custom_fields.record_type",
    ],
    section: [
      "section",
      "metadata.section",
      "custom_fields.section",
    ],
    provider_xml_tag: [
      "provider_xml_tag",
      "metadata.provider_xml_tag",
      "custom_fields.provider_xml_tag",
    ],
    transaction_id: [
      "transaction_id",
      "metadata.transaction_id",
      "custom_fields.transaction_id",
    ],
    amount: [
      "financial.amount",
      "amount",
      "metadata.amount",
      "custom_fields.amount",
    ],
    fee_amount: [
      "fee_amount",
      "metadata.fee_amount",
      "custom_fields.fee_amount",
      "trade_fee",
      "metadata.trade_fee",
      "custom_fields.trade_fee",
    ],
    adjustment_amount: [
      "adjustment_amount",
      "metadata.adjustment_amount",
      "custom_fields.adjustment_amount",
      "balance_adjustment_amount",
      "metadata.balance_adjustment_amount",
      "custom_fields.balance_adjustment_amount",
    ],
    trade_fee: [
      "trade_fee",
      "metadata.trade_fee",
      "custom_fields.trade_fee",
    ],
    transaction_type: [
      "transaction_type",
      "metadata.transaction_type",
      "custom_fields.transaction_type",
    ],
    conid: [
      "conid",
      "metadata.conid",
      "custom_fields.conid",
    ],
    security_id_type: [
      "instrument.security_id_type",
      "security_id_type",
      "metadata.security_id_type",
      "custom_fields.security_id_type",
    ],
    provider_reference: [
      "provider_reference",
      "metadata.provider_reference",
      "custom_fields.provider_reference",
    ],
    activity_kind: [
      "activity_kind",
      "metadata.activity_kind",
      "custom_fields.activity_kind",
    ],
    source_deal_id: [
      "source_deal_id",
      "metadata.source_deal_id",
      "provider.original_deal_id",
      "deal_id",
    ],
    activity_id: [
      "activity_id",
      "metadata.activity_id",
    ],
    activity_type: [
      "activity_type",
      "metadata.activity_type",
      "custom_fields.activity_type",
    ],
    category: [
      "category",
      "metadata.category",
      "custom_fields.category",
    ],
    severity: [
      "severity",
      "metadata.severity",
      "custom_fields.severity",
    ],
    message: [
      "message",
      "metadata.message",
      "custom_fields.message",
      "metadata.order_action_source",
      "custom_fields.order_action_source",
      "custom_fields.note",
    ],
    occurred_at: [
      "timing.created_at",
      "occurred_at",
      "metadata.occurred_at",
      "custom_fields.occurred_at",
      "metadata.timestamp",
      "custom_fields.timestamp",
    ],
    reference_id: [
      "reference_id",
      "metadata.reference_id",
      "custom_fields.reference_id",
      "metadata.transaction_id",
      "custom_fields.transaction_id",
    ],
    terminal_id: [
      "terminal_id",
    ],
    server_id: [
      "server_id",
    ],
    details: [
      "details",
      "custom_fields.details",
      "metadata.details",
      "metadata.order_action_source",
      "custom_fields.order_action_source",
      "custom_fields.note",
    ],
    schema_id: [
      "custom_fields.schema_id",
      "schema_id",
    ],
    schema_version: [
      "custom_fields.schema_version",
      "schema_version",
    ],
    evidence_role: [
      "custom_fields.evidence_role",
      "evidence_role",
    ],
    description: [
      "custom_fields.description",
      "description",
    ],
    deal_type: [
      "trading.deal_type",
      "deal_type",
    ],
    deal_time: [
      "timing.executed_at",
      "deal_time",
    ],
    // Sierra Chart provider-derived CUSTOM report fields.
    sierra_report_surface: [
      "sierra_report_surface",
      "metadata.sierra_report_surface",
      "custom_fields.sierra_report_surface",
    ],
    symbol_scope: [
      "symbol_scope",
      "metadata.symbol_scope",
      "custom_fields.symbol_scope",
    ],
    account_scope: [
      "account_scope",
      "metadata.account_scope",
      "custom_fields.account_scope",
    ],
    currency_display: [
      "currency_display",
      "metadata.currency_display",
      "custom_fields.currency_display",
    ],
    statistics_groups: [
      "statistics_groups",
      "metadata.statistics_groups",
      "custom_fields.statistics_groups",
    ],
    row_role: [
      "row_role",
      "metadata.row_role",
      "custom_fields.row_role",
    ],
    report_generated_at: [
      "report_generated_at",
      "metadata.report_generated_at",
      "custom_fields.report_generated_at",
      "custom_fields.report_when_generated",
    ],
    metric_name: [
      "metric_name",
      "metadata.metric_name",
      "custom_fields.metric_name",
    ],
    chart: [
      "chart",
      "metadata.chart",
      "custom_fields.chart",
    ],
    daily_pnl: [
      "daily_pnl",
      "daily_profit_loss",
      "daily_pl",
      "metadata.daily_pnl",
      "metadata.daily_profit_loss",
      "custom_fields.daily_pnl",
      "custom_fields.daily_profit_loss",
    ],
    open_pnl: [
      "open_pnl",
      "open_profit_loss",
      "open_pl",
      "metadata.open_pnl",
      "metadata.open_profit_loss",
      "custom_fields.open_pnl",
      "custom_fields.open_profit_loss",
    ],
    closed_pnl: [
      "closed_pnl",
      "closed_profit_loss",
      "closed_pl",
      "closed_trade_profit_loss",
      "closed_trades_profit_loss",
      "metadata.closed_pnl",
      "metadata.closed_profit_loss",
      "custom_fields.closed_pnl",
      "custom_fields.closed_profit_loss",
      "custom_fields.closed_trade_profit_loss",
      "custom_fields.closed_trades_profit_loss",
    ],
    daily_net_pnl: [
      "daily_net_pnl",
      "daily_net_profit_loss",
      "daily_net_pl",
      "metadata.daily_net_pnl",
      "custom_fields.daily_net_pnl",
    ],
    last_trade_pnl: [
      "last_trade_pnl",
      "last_trade_profit_loss",
      "last_trade_pl",
      "metadata.last_trade_pnl",
      "custom_fields.last_trade_pnl",
    ],
    last_price_used: [
      "last_price_used",
      "last_price",
      "last_trade_price",
      "metadata.last_price_used",
      "metadata.last_price",
      "custom_fields.last_price_used",
      "custom_fields.last_price",
    ],
    open_quantity: [
      "open_quantity",
      "open_position_quantity",
      "open_trades_open_quantity",
      "metadata.open_quantity",
      "custom_fields.open_quantity",
    ],
    open_avg_price: [
      "open_avg_price",
      "open_average_price",
      "metadata.open_avg_price",
      "custom_fields.open_avg_price",
    ],
    total_fills_daily: [
      "total_fills_daily",
      "total_fills",
      "daily_fills",
      "number_of_fills",
      "metadata.total_fills_daily",
      "custom_fields.total_fills_daily",
    ],
    total_profit: [
      "total_profit",
      "closed_trades_total_profit",
      "total_profit_loss",
      "metadata.total_profit",
      "metadata.closed_trades_total_profit",
      "metadata.total_profit_loss",
      "custom_fields.total_profit",
      "custom_fields.closed_trades_total_profit",
      "custom_fields.total_profit_loss",
    ],
    total_loss: [
      "total_loss",
      "closed_trades_total_loss",
      "total_loss_amount",
      "metadata.total_loss",
      "metadata.closed_trades_total_loss",
      "metadata.total_loss_amount",
      "custom_fields.total_loss",
      "custom_fields.closed_trades_total_loss",
      "custom_fields.total_loss_amount",
    ],
    num_trades: [
      "num_trades",
      "total_trades",
      "number_of_trades",
      "number_of_trade",
      "metadata.num_trades",
      "metadata.total_trades",
      "metadata.number_of_trades",
      "custom_fields.num_trades",
      "custom_fields.total_trades",
      "custom_fields.number_of_trades",
    ],
    percent_profitable: [
      "percent_profitable",
      "metadata.percent_profitable",
      "custom_fields.percent_profitable",
    ],
    flat_to_flat_percent_profitable: [
      "flat_to_flat_percent_profitable",
      "metadata.flat_to_flat_percent_profitable",
      "custom_fields.flat_to_flat_percent_profitable",
    ],
    total_quantity_filled: [
      "total_quantity_filled",
      "total_filled_quantity",
      "metadata.total_quantity_filled",
      "metadata.total_filled_quantity",
      "custom_fields.total_quantity_filled",
      "custom_fields.total_filled_quantity",
    ],
    total_flat_to_flat_trades: [
      "total_flat_to_flat_trades",
      "total_flattoflat_trades",
      "metadata.total_flat_to_flat_trades",
      "custom_fields.total_flat_to_flat_trades",
    ],
    drawdown: [
      "drawdown",
      "drawdown_daily",
      "maximum_drawdown",
      "max_drawdown",
      "metadata.drawdown",
      "metadata.drawdown_daily",
      "custom_fields.drawdown",
      "custom_fields.drawdown_daily",
      "metadata.maximum_drawdown",
      "custom_fields.maximum_drawdown",
    ],
    runup: [
      "runup",
      "runup_daily",
      "maximum_runup",
      "max_runup",
      "metadata.runup",
      "metadata.runup_daily",
      "custom_fields.runup",
      "custom_fields.runup_daily",
      "metadata.maximum_runup",
      "custom_fields.maximum_runup",
    ],
    equity_peak: [
      "equity_peak",
      "peak_equity",
      "highest_equity",
      "equity_high",
      "metadata.equity_peak",
      "custom_fields.equity_peak",
    ],
    equity_valley: [
      "equity_valley",
      "valley_equity",
      "lowest_equity",
      "equity_low",
      "metadata.equity_valley",
      "custom_fields.equity_valley",
    ],
    maximum_open_profit: [
      "maximum_open_profit",
      "max_open_profit",
      "metadata.maximum_open_profit",
      "custom_fields.maximum_open_profit",
    ],
    maximum_open_loss: [
      "maximum_open_loss",
      "max_open_loss",
      "metadata.maximum_open_loss",
      "custom_fields.maximum_open_loss",
    ],
    flat_to_flat_max_open_profit: [
      "flat_to_flat_max_open_profit",
      "metadata.flat_to_flat_max_open_profit",
      "custom_fields.flat_to_flat_max_open_profit",
    ],
    flat_to_flat_max_open_loss: [
      "flat_to_flat_max_open_loss",
      "metadata.flat_to_flat_max_open_loss",
      "custom_fields.flat_to_flat_max_open_loss",
    ],
    expectancy: [
      "expectancy",
      "metadata.expectancy",
      "custom_fields.expectancy",
    ],
    average_trade: [
      "average_trade",
      "avg_trade",
      "average_trade_profit_loss",
      "metadata.average_trade",
      "metadata.avg_trade",
      "custom_fields.average_trade",
      "custom_fields.avg_trade",
    ],
    avg_winner: [
      "avg_winner",
      "average_winning_trade",
      "metadata.avg_winner",
      "custom_fields.avg_winner",
    ],
    avg_loser: [
      "avg_loser",
      "average_losing_trade",
      "metadata.avg_loser",
      "custom_fields.avg_loser",
    ],
    largest_winner: [
      "largest_winner",
      "largest_winning_trade",
      "metadata.largest_winner",
      "custom_fields.largest_winner",
    ],
    largest_loser: [
      "largest_loser",
      "largest_losing_trade",
      "metadata.largest_loser",
      "custom_fields.largest_loser",
    ],
    entry_efficiency: [
      "entry_efficiency",
      "metadata.entry_efficiency",
      "custom_fields.entry_efficiency",
    ],
    exit_efficiency: [
      "exit_efficiency",
      "metadata.exit_efficiency",
      "custom_fields.exit_efficiency",
    ],
    total_efficiency: [
      "total_efficiency",
      "metadata.total_efficiency",
      "custom_fields.total_efficiency",
    ],
    order_fills_start_datetime: [
      "order_fills_start_datetime",
      "order_fills_start_date_time",
      "metadata.order_fills_start_datetime",
      "custom_fields.order_fills_start_datetime",
    ],
    first_fill: [
      "first_fill",
      "first_fill_time",
      "metadata.first_fill",
      "custom_fields.first_fill",
    ],
    last_fill: [
      "last_fill",
      "last_fill_time",
      "metadata.last_fill",
      "custom_fields.last_fill",
    ],
    daily_date: [
      "daily_date",
      "metadata.daily_date",
      "custom_fields.daily_date",
    ],
    flat_to_flat_profit_loss: [
      "flat_to_flat_profit_loss",
      "metadata.flat_to_flat_profit_loss",
      "custom_fields.flat_to_flat_profit_loss",
    ],
    stat_all_trades_value: [
      "stat_all_trades_value",
      "metadata.stat_all_trades_value",
      "custom_fields.stat_all_trades_value",
    ],
    stat_long_trades_value: [
      "stat_long_trades_value",
      "metadata.stat_long_trades_value",
      "custom_fields.stat_long_trades_value",
    ],
    stat_short_trades_value: [
      "stat_short_trades_value",
      "metadata.stat_short_trades_value",
      "custom_fields.stat_short_trades_value",
    ],
    stat_daily_trades_value: [
      "stat_daily_trades_value",
      "metadata.stat_daily_trades_value",
      "custom_fields.stat_daily_trades_value",
    ],
    average_price: [
      "trading.average_price",
      "average_price",
    ],

  };

  if (field === "duration") {
    const providerDuration = readFirst(
      roots,
      aliases.duration,
    );
    if (hasValue(providerDuration)) {
      return providerDuration;
    }

    const surfaceValue = readFirst(
      roots,
      [
        "sierra_report_surface",
        "metadata.sierra_report_surface",
        "custom_fields.sierra_report_surface",
      ],
    );
    const aggregateSierraSurface = [
      "trade_statistics",
      "trade_statistics_for_charts",
      "account_statistics",
      "period_trade_statistics",
    ].includes(String(surfaceValue ?? ""));

    // Sierra aggregate/custom report surfaces do not define lifecycle duration
    // for the aggregate record. Do not synthesize 0m 0s from unrelated timing
    // fields; the original Evidence Explorer semantics are Not captured.
    if (aggregateSierraSurface) {
      return undefined;
    }

    const openedAt = canonicalFieldValue(
      "opened_at",
      record,
      canonical,
      provenance,
    );
    const closedAt = canonicalFieldValue(
      "closed_at",
      record,
      canonical,
      provenance,
    );

    return formatDuration(openedAt, closedAt);
  }

  if (field === "native_identifiers") {
    return {
      ticket_id:
        record.provider.original_ticket_id,
      order_id:
        record.provider.original_order_id,
      execution_id:
        record.provider.original_execution_id,
      deal_id:
        record.provider.original_deal_id,
      position_id:
        record.provider.original_position_id,
      trade_id: readFirst(
        roots,
        [
          "trading.broker_trade_id",
          "broker_trade_id",
          "metadata.broker_trade_id",
          "custom_fields.broker_trade_id",
          "trading.provider_trade_id",
          "provider_trade_id",
        ],
      ),
      trade_reference: readFirst(
        roots,
        [
          "trading.trade_reference",
          "trade_reference",
          "metadata.trade_reference",
          "custom_fields.trade_reference",
        ],
      ),
      transaction_id: readFirst(
        roots,
        [
          "transaction_id",
          "metadata.transaction_id",
          "custom_fields.transaction_id",
        ],
      ),
      security_id: readFirst(
        roots,
        [
          "instrument.security_id",
          "security_id",
          "metadata.security_id",
          "custom_fields.security_id",
        ],
      ),
    };
  }

  if (field === "synchronization") {
    return {
      session:
        record.synchronization_session,
      batch:
        record.synchronization_batch,
      sequence:
        (
          provenance?.metadata &&
          typeof provenance.metadata === "object"
            ? (
                provenance.metadata as UnknownRecord
              ).synchronization_sequence
            : undefined
        ),
    };
  }

  // Margin fields are provider financial-state facts. For these fields we must
  // preserve an explicit null instead of skipping it and falling through to a
  // synthetic/default zero from another wrapper layer. Conversely, a provider
  // value of 0 is valid and must continue to render as 0. Prefer the closest
  // provider/record surfaces before normalized canonical payloads.
  const marginFields = new Set([
    "used_margin",
    "free_margin",
    "margin_level",
    "maintenance_margin",
    "initial_margin",
    "intraday_margin",
    "position_margin",
    "buying_power",
    "excess_initial_margin",
    "excess_maintenance_margin",
  ]);

  if (marginFields.has(field)) {
    const marginRoots: unknown[] = [
      record.provider,
      record,
      record.metadata,
      canonical?.financial,
      canonical?.provider,
      canonical,
      canonical?.metadata,
      provenance,
      provenance?.metadata,
    ];

    const marginPaths = aliases[field] ?? [
      `financial.${field}`,
      field,
    ];

    for (const root of marginRoots) {
      for (const path of marginPaths) {
        const result = readPathWithPresence(root, path);
        if (result.found) {
          return result.value;
        }
      }
    }

    return undefined;
  }

  return readFirst(
    roots,
    aliases[field] ?? [
      `custom_fields.${field}`,
      field,
    ],
  );
}

function formatNativeIdentifiers(value: unknown): string {
  if (!isRecord(value)) {
    return displayValue(value);
  }

  const labels: Record<string, string> = {
    ticket_id: "Ticket",
    order_id: "Order",
    execution_id: "Execution",
    deal_id: "Deal",
    position_id: "Position",
    trade_id: "Trade",
    trade_reference: "Trade Reference",
  sierra_report_surface: "Sierra Report Surface",
  metric_name: "Metric",
  daily_pnl: "Daily P/L",
  open_pnl: "Open P/L",
  net_pnl: "Net P/L",
  closed_pnl: "Closed P/L",
  daily_net_pnl: "Daily Net P/L",
  last_trade_pnl: "Last Trade P/L",
  last_price_used: "Last Price Used",
  open_quantity: "Open Quantity",
  open_avg_price: "Open Average Price",
  total_fills_daily: "Total Fills (Daily)",
  total_profit: "Total Profit",
  total_loss: "Total Loss",
  num_trades: "Number of Trades",
  percent_profitable: "Percent Profitable",
  flat_to_flat_percent_profitable: "Flat-to-Flat % Profitable",
  total_quantity_filled: "Total Quantity Filled",
  total_flat_to_flat_trades: "Total Flat-to-Flat Trades",
  maximum_open_profit: "Maximum Open Profit",
  maximum_open_loss: "Maximum Open Loss",
  expectancy: "Expectancy",
  average_trade: "Average Trade",
  avg_winner: "Average Winner",
  avg_loser: "Average Loser",
  largest_winner: "Largest Winner",
  largest_loser: "Largest Loser",
  entry_efficiency: "Entry Efficiency",
  exit_efficiency: "Exit Efficiency",
  total_efficiency: "Total Efficiency",
  order_fills_start_datetime: "Order Fills Start Date-Time",
  first_fill: "First Fill",
  last_fill: "Last Fill",
  daily_date: "Daily Date",
    transaction_id: "Transaction",
    security_id: "Security ID",
  };

  const entries = Object.entries(value)
    .filter(([, item]) => hasValue(item))
    .map(
      ([key, item]) =>
        `${labels[key] ?? titleForField(key)}: ${displayValue(item)}`,
    );

  return entries.length
    ? entries.join(" • ")
    : "Not captured";
}

function formatSynchronization(value: unknown): string {
  if (!isRecord(value)) {
    return displayValue(value);
  }

  const entries = Object.entries(value)
    .filter(([, item]) => hasValue(item))
    .map(
      ([key, item]) =>
        `${titleForField(key)}: ${displayValue(item)}`,
    );

  return entries.length
    ? entries.join(" • ")
    : "Not captured";
}

function formatterForField(
  field: string,
  timezone: string,
  locale: string,
  dateFormat: string,
): ((value: unknown) => string) | undefined {
  if (
    [
      "opened_at",
      "closed_at",
      "created_at",
      "updated_at",
      "executed_at",
      "execution_time",
      "timestamp",
      "occurred_at",
      "deal_time",
      "from_time",
      "to_time",
      "connected_at",
      "disconnected_at",
      "last_heartbeat",
      "login_time",
      "logout_time",
      "expiration_time",
      "token_expiration",
      "established_at",
      "market_timestamp",
      "quote_timestamp",
    ].includes(field)
  ) {
    return (value) => formatTimestamp(value, timezone, locale, dateFormat);
  }

  if (field === "native_identifiers") {
    return formatNativeIdentifiers;
  }

  if (field === "synchronization") {
    return formatSynchronization;
  }

  return undefined;
}

function ContractCompletenessSummary({
  evidenceType,
  provenance,
}: {
  evidenceType: string;
  provenance: UnknownRecord | null;
}) {
  const assessment =
    provenance?.evidence_completeness &&
    typeof provenance.evidence_completeness === "object"
      ? provenance.evidence_completeness as EvidenceCompleteness
      : null;

  if (!assessment) {
    return null;
  }

  const score =
    typeof assessment.score === "number"
      ? assessment.score
      : null;

  const missingRequired =
    assessment.missing_required_fields ?? [];

  const missingConditional =
    assessment.missing_conditional_fields ?? [];

  const status =
    missingRequired.length > 0
      ? "INCOMPLETE"
      : missingConditional.length > 0
        ? "PARTIAL"
        : "COMPLETE";

  const statusClass =
    status === "COMPLETE"
      ? "border-emerald-200 bg-emerald-50 text-emerald-700"
      : status === "PARTIAL"
        ? "border-amber-200 bg-amber-50 text-amber-700"
        : "border-red-200 bg-red-50 text-red-700";

  return (
    <Section title="Evidence Completeness">
      <div className="grid gap-5 md:grid-cols-4">
        <Field
          label="Evidence Type"
          value={evidenceType}
        />

        <Field
          label="Completeness Score"
          value={
            score !== null
              ? `${score.toFixed(2)}%`
              : null
          }
        />

        <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-4">
          <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-slate-400">
            Contract Status
          </div>

          <div
            className={`mt-2 inline-flex rounded-full border px-3 py-1 text-xs font-semibold ${statusClass}`}
          >
            {status}
          </div>
        </div>

        <Field
          label="Required Coverage"
          value={
            assessment.required
              ? `${assessment.required.present} / ${assessment.required.total}`
              : null
          }
        />
      </div>

      <div className="mt-5 grid gap-5 md:grid-cols-2">
        <div className="rounded-xl border border-red-200 bg-red-50 p-4">
          <div className="text-xs font-semibold uppercase tracking-wider text-red-700">
            Missing Required
          </div>

          <div className="mt-3 flex flex-wrap gap-2">
            {missingRequired.length === 0 ? (
              <span className="text-sm text-red-700">
                None
              </span>
            ) : (
              missingRequired.map((field) => (
                <span
                  key={field}
                  className="rounded-full bg-white px-3 py-1 text-xs font-medium text-red-700 ring-1 ring-red-200"
                >
                  {titleForField(field)}
                </span>
              ))
            )}
          </div>
        </div>

        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
          <div className="text-xs font-semibold uppercase tracking-wider text-amber-700">
            Missing Conditional
          </div>

          <div className="mt-3 flex flex-wrap gap-2">
            {missingConditional.length === 0 ? (
              <span className="text-sm text-amber-700">
                None
              </span>
            ) : (
              missingConditional.map((field) => (
                <span
                  key={field}
                  className="rounded-full bg-white px-3 py-1 text-xs font-medium text-amber-700 ring-1 ring-amber-200"
                >
                  {titleForField(field)}
                </span>
              ))
            )}
          </div>
        </div>
      </div>
    </Section>
  );
}

function EvidenceContractSections({
  evidenceType,
  record,
  canonical,
  provenance,
}: {
  evidenceType: string;
  record: V2EvidenceRegistryDetail;
  canonical: UnknownRecord | null;
  provenance: UnknownRecord | null;
}) {
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  if (isInstitutionalSourceEvidence(record, evidenceType, canonical, provenance)) {
    return (
      <div className="space-y-6">
        <InstitutionalSourceDetailSection
          evidenceType={evidenceType}
          record={record}
          canonical={canonical}
          provenance={provenance}
        />
      </div>
    );
  }

  const sections =
    evidenceType === "CUSTOM"
      ? customEvidenceSections(record, canonical, provenance)
      : detailSectionsFor(evidenceType);

  return (
    <div className="space-y-6">
      {sections.map((section) => (
        <Section
          key={`${evidenceType}-${section.title}`}
          title={section.title}
        >
          <div className="grid gap-5 md:grid-cols-2 xl:grid-cols-3">
            {section.fields.map((field) => {
              const rawValue =
                canonicalFieldValue(
                  field,
                  record,
                  canonical,
                  provenance,
                );
              const value = rawValue;

              return (
                <Field
                  key={field}
                  label={titleForField(field)}
                  value={value}
                  mono={
                    field.endsWith("_id") ||
                    field === "evidence_hash" ||
                    field === "native_identifiers"
                  }
                  formatter={formatterForField(field, timezone, locale, dateFormat)}
                />
              );
            })}
          </div>
        </Section>
      ))}
    </div>
  );
}



function ScoreField({
  label,
  value,
}: {
  label: string;
  value: unknown;
}) {
  return (
    <Field
      label={label}
      value={
        typeof value === "number"
          ? `${value.toFixed(2)} / 100`
          : value
      }
    />
  );
}

function ProvenanceDashboard({
  record,
  provenance,
  canonical,
  synchronizedAt,
}: {
  record: V2EvidenceRegistryDetail;
  provenance: UnknownRecord | null;
  canonical: UnknownRecord | null;
  synchronizedAt: string | null;
}) {
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const timestampFormatter = (value: unknown) => formatTimestamp(value, timezone, locale, dateFormat);
  const scores = isRecord(provenance?.scores)
    ? provenance?.scores
    : null;

  const provider = record.provider;

  const nativeIdentifiers = {
    ticket_id:
      provider.original_ticket_id,
    order_id:
      provider.original_order_id,
    execution_id:
      provider.original_execution_id,
    deal_id:
      provider.original_deal_id,
    position_id:
      provider.original_position_id,
  };

  const acquisitionSource =
    readFirst(
      [
        provenance,
        provenance?.metadata,
        canonical?.provenance,
        canonical?.metadata,
      ],
      [
        "source",
        "metadata.source",
        "metadata.evidence_source",
        "acquisition_source",
        "evidence_origin",
      ],
    );

  const connectorName =
    readFirst(
      [
        provenance,
        provenance?.metadata,
        canonical?.provenance,
      ],
      [
        "connector_name",
        "metadata.connector_name",
      ],
    );

  const connectorVersion =
    readFirst(
      [
        provenance,
        provenance?.metadata,
        canonical?.provenance,
      ],
      [
        "connector_version",
        "metadata.connector_version",
      ],
    );

  const translatorName =
    readFirst(
      [
        provenance,
        provenance?.metadata,
        canonical?.provenance,
      ],
      [
        "translator_name",
        "metadata.translator_name",
      ],
    );

  const translatorVersion =
    readFirst(
      [
        provenance,
        provenance?.metadata,
        canonical?.provenance,
      ],
      [
        "translator_version",
        "metadata.translator_version",
      ],
    );

  const evidenceOrigin =
    readFirst(
      [
        provenance,
        provenance?.metadata,
        canonical?.provenance,
      ],
      [
        "evidence_origin",
        "origin",
        "native_object_type",
        "raw_object_type",
      ],
    );

  const provenanceLevel =
    readFirst(
      [
        provenance,
        canonical?.provenance,
      ],
      [
        "provenance_level",
        "metadata.provenance_level",
      ],
    );

  const receivedAt =
    readFirst(
      [provenance],
      ["received_at", "captured_at"],
    );

  const synchronizationSequence =
    readFirst(
      [
        provenance,
        provenance?.metadata,
      ],
      [
        "synchronization_sequence",
        "metadata.synchronization_sequence",
      ],
    );

  return (
    <div className="space-y-6">
      <Section title="Source Authority">
        <div className="grid gap-5 md:grid-cols-3">
          <Field
            label="Provider"
            value={provider.provider_name}
          />
          <Field
            label="Platform"
            value={provider.provider_platform}
          />
          <Field
            label="Environment / State"
            value={
              isInstitutionalSourceEvidence(record, record.evidence_type, canonical, provenance)
                ? institutionalEnvironmentState(record, canonical, provenance)
                : (record.metadata?.environment ?? provider.account_state)
            }
          />
          <Field
            label="Account ID"
            value={provider.broker_account_id}
            mono
          />
          <Field
            label="Account Name"
            value={provider.broker_account_name}
          />
          <Field
            label="Broker / Server"
            value={readFirst(
              [
                canonical,
                canonical?.provider,
                canonical?.metadata,
                provenance,
                provenance?.metadata,
                record.provider,
                record.metadata,
                record,
              ],
              [
                "provider.broker_server",
                "broker_server",
                "server_name",
                "metadata.broker_server",
                "metadata.server_name",
                "custom_fields.broker_server",
                "custom_fields.server_name",
              ],
            )}
          />
          <Field
            label="Currency"
            value={evidenceCurrencyValue(record, canonical, provenance)}
          />
          <Field
            label="Evidence Origin"
            value={evidenceOrigin}
          />
          <Field
            label="Source"
            value={acquisitionSource}
          />
        </div>
      </Section>

      <Section title="Native Identity">
        <div className="grid gap-5 md:grid-cols-3">
          <Field
            label="Provider Ticket ID"
            value={nativeIdentifiers.ticket_id}
            mono
          />
          <Field
            label="Provider Order ID"
            value={nativeIdentifiers.order_id}
            mono
          />
          <Field
            label="Provider Execution ID"
            value={nativeIdentifiers.execution_id}
            mono
          />
          <Field
            label="Provider Deal ID"
            value={nativeIdentifiers.deal_id}
            mono
          />
          <Field
            label="Provider Position ID"
            value={nativeIdentifiers.position_id}
            mono
          />
        </div>
      </Section>

      <Section title="Acquisition">
        <div className="grid gap-5 md:grid-cols-3">
          <Field
            label="Evidence Origin"
            value={evidenceOrigin}
          />
          <Field
            label="Connector"
            value={connectorName}
          />
          <Field
            label="Connector Version"
            value={connectorVersion}
          />
          <Field
            label="Translator"
            value={translatorName}
          />
          <Field
            label="Translator Version"
            value={translatorVersion}
          />
          <Field
            label="Received At"
            value={receivedAt}
            formatter={timestampFormatter}
          />
        </div>
      </Section>

      <Section title="Synchronization">
        <div className="grid gap-5 md:grid-cols-3">
          <Field
            label="Session"
            value={record.synchronization_session}
            mono
          />
          <Field
            label="Batch"
            value={record.synchronization_batch}
            mono
          />
          <Field
            label="Sequence"
            value={synchronizationSequence}
          />
          <Field
            label="Registered At"
            value={record.registered_at_utc}
            formatter={timestampFormatter}
          />
          <Field
            label="Synchronized At"
            value={synchronizedAt}
            formatter={timestampFormatter}
          />
          <Field
            label="Registry Timezone"
            value={record.registered_at_timezone}
          />
        </div>
      </Section>

      <Section title="Integrity">
        <div className="grid gap-5 md:grid-cols-3">
          <Field
            label="Evidence Hash"
            value={record.evidence_hash}
            mono
          />
          <Field
            label="Payload Hash"
            value={record.payload_hash}
            mono
          />
          <Field
            label="Evidence Version"
            value={record.evidence_version}
          />
          <Field
            label="Payload Size"
            value={
              record.evidence_payload_size !== null
                ? `${record.evidence_payload_size} bytes`
                : null
            }
          />
          <Field
            label="Canonical Evidence ID"
            value={record.canonical_evidence_id}
            mono
          />
        </div>
      </Section>

      <Section title="Evidence Quality">
        <div className="grid gap-5 md:grid-cols-3">
          <ScoreField
            label="Integrity Score"
            value={scores?.integrity_score}
          />
          <ScoreField
            label="Authenticity Score"
            value={scores?.authenticity_score}
          />
          <ScoreField
            label="Completeness Score"
            value={scores?.completeness_score}
          />
          <ScoreField
            label="Synchronization Score"
            value={scores?.synchronization_score}
          />
          <ScoreField
            label="Canonicalization Score"
            value={scores?.canonicalization_score}
          />
          <ScoreField
            label="Overall Score"
            value={scores?.overall_score}
          />
        </div>
      </Section>

      <Section title="Lineage Record">
        <div className="grid gap-5 md:grid-cols-3">
          <Field
            label="Provenance Level"
            value={provenanceLevel}
          />
          <Field
            label="Received At"
            value={receivedAt}
            formatter={timestampFormatter}
          />
          <Field
            label="Workspace ID"
            value={record.workspace_id}
          />
        </div>
      </Section>
    </div>
  );
}

function ForensicPayloadViewer({
  canonical,
  provenance,
  record,
}: {
  canonical: UnknownRecord | null;
  provenance: UnknownRecord | null;
  record: V2EvidenceRegistryDetail;
}) {
  const { timezone, locale, dateFormat } = useWorkspaceTime();
  const timestampFormatter = (value: unknown) => formatTimestamp(value, timezone, locale, dateFormat);
  const [activeTab, setActiveTab] = useState<
    "canonical" | "provider" | "provenance" | "hashes"
  >("canonical");

  const providerPayload =
    readFirst(
      [canonical],
      [
        "raw_payload",
        "provider_payload",
        "raw_provider_payload",
        "provider.raw_payload",
      ],
    );

  const providerRegistryView = {
    provider: record.provider.provider_name,
    platform: record.provider.provider_platform,
    account_id: record.provider.broker_account_id,
    account_name: record.provider.broker_account_name,
    environment: isInstitutionalSourceEvidence(record, record.evidence_type, canonical, provenance)
      ? institutionalEnvironmentState(record, canonical, provenance)
      : record.provider.account_state,
    currency: evidenceCurrencyValue(record, canonical, provenance),
    broker_server: readFirst(
      [
        canonical,
        canonical?.provider,
        canonical?.metadata,
        provenance,
        provenance?.metadata,
        record.provider,
        record.metadata,
        record,
      ],
      [
        "provider.broker_server",
        "broker_server",
        "server_name",
        "metadata.broker_server",
        "metadata.server_name",
        "custom_fields.broker_server",
        "custom_fields.server_name",
      ],
    ),
    original_ticket_id:
      record.provider.original_ticket_id,
    original_order_id:
      record.provider.original_order_id,
    original_execution_id:
      record.provider.original_execution_id,
    original_deal_id:
      record.provider.original_deal_id,
    original_position_id:
      record.provider.original_position_id,
  };

  const hasProviderPayload =
    providerPayload !== undefined;

  const canonicalProviderSection =
    isRecord(canonical?.provider)
      ? canonical.provider
      : null;

  const canonicalSections = [
    "identity",
    "provider",
    "timing",
    "trading",
    "instrument",
    "execution",
    "financial",
    "metadata",
    "provenance",
  ].filter((key) =>
    isRecord(canonical?.[key]),
  );

  const rawSummary =
    isRecord(canonical?.metadata)
      ? {
          evidence_type:
            canonical?.evidence_type,
          canonical_evidence_id:
            readPath(
              canonical,
              "identity.canonical_evidence_id",
            ),
          provider_name:
            readPath(
              canonical,
              "provider.provider_name",
            ),
          provider_platform:
            readPath(
              canonical,
              "provider.provider_platform",
            ),
        }
      : null;

  const hashes = {
    evidence_hash:
      record.evidence_hash,
    payload_hash:
      record.payload_hash,
    canonical_evidence_id:
      record.canonical_evidence_id,
    evidence_version:
      record.evidence_version,
  };

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="border-b border-slate-200 px-6 py-5">
        <div className="text-sm font-semibold uppercase tracking-[0.14em] text-slate-500">
          Raw / Canonical Evidence
        </div>
        <p className="mt-2 text-xs leading-5 text-slate-500">
          Forensic representation of the persisted evidence. The
          semantic evidence contract above explains meaning; this
          layer preserves the actual registry payload and lineage
          objects.
        </p>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-slate-200 bg-slate-50/70 px-6 py-3">
        {(
          [
            ["canonical", "Canonical Payload"],
            ["provider", "Provider Source"],
            ["provenance", "Provenance Payload"],
            ["hashes", "Hashes & Registry"],
          ] as const
        ).map(([tab, label]) => {
          return (
            <button
              key={tab}
              type="button"
              disabled={false}
              onClick={() =>
                setActiveTab(tab)
              }
              className={`rounded-lg px-3 py-2 text-xs font-semibold transition ${
                activeTab === tab
                  ? "bg-slate-950 text-white"
                  : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-slate-100"
              }`}
            >
              {label}
            </button>
          );
        })}
      </div>

      <div className="p-6">
        {activeTab === "canonical" && (
          <div className="space-y-5">
            <div className="grid gap-4 md:grid-cols-3">
              <Field
                label="Payload Sections"
                value={
                  canonicalSections.length
                    ? canonicalSections.join(", ")
                    : null
                }
              />
              <Field
                label="Canonical ID"
                value={
                  record.canonical_evidence_id
                }
                mono
              />
              <Field
                label="Evidence Type"
                value={
                  record.evidence_type
                }
              />
            </div>

            <JsonViewer value={canonical} />
          </div>
        )}

        {activeTab === "provider" && (
          <div className="space-y-5">
            <div className="grid gap-5 md:grid-cols-3">
              <Field
                label="Provider"
                value={record.provider.provider_name}
              />
              <Field
                label="Platform"
                value={record.provider.provider_platform}
              />
              <Field
                label="Account"
                value={record.provider.broker_account_id}
                mono
              />
              <Field
                label="Account Name"
                value={record.provider.broker_account_name}
              />
              <Field
                label="Environment / State"
                value={
                  isInstitutionalSourceEvidence(record, record.evidence_type, canonical, provenance)
                    ? institutionalEnvironmentState(record, canonical, provenance)
                    : record.provider.account_state
                }
              />
              <Field
                label="Currency"
                value={evidenceCurrencyValue(record, canonical, provenance)}
              />
              <Field
                label="Broker / Server"
                value={readFirst(
                  [
                    canonical,
                    canonical?.provider,
                    canonical?.metadata,
                    provenance,
                    provenance?.metadata,
                    record.provider,
                    record.metadata,
                    record,
                  ],
                  [
                    "provider.broker_server",
                    "broker_server",
                    "server_name",
                    "metadata.broker_server",
                    "metadata.server_name",
                    "custom_fields.broker_server",
                    "custom_fields.server_name",
                  ],
                )}
              />
            </div>

            {canonicalProviderSection && (
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-5">
                <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Canonical Provider Section
                </div>
                <div className="mt-4 grid gap-4 md:grid-cols-3">
                  {Object.entries(canonicalProviderSection).map(
                    ([key, value]) => (
                      <Field
                        key={key}
                        label={titleForField(key)}
                        value={value}
                        mono={key.endsWith("_id")}
                      />
                    ),
                  )}
                </div>
              </div>
            )}

            <div className="rounded-xl border border-slate-200 bg-white p-5">
              <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
                Provider-Sourced Registry Identity
              </div>
              <div className="mt-4 grid gap-4 md:grid-cols-3">
                {Object.entries(providerRegistryView).map(
                  ([key, value]) => (
                    <Field
                      key={key}
                      label={titleForField(key)}
                      value={value}
                      mono={key.endsWith("_id")}
                    />
                  ),
                )}
              </div>
            </div>

            {hasProviderPayload ? (
              <div>
                <div className="mb-3 text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Provider-Native Payload
                </div>
                <JsonViewer value={providerPayload} />
              </div>
            ) : (
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-5 text-sm text-amber-800">
                A separate provider-native raw payload was not
                persisted for this record. The structured provider
                source above is therefore the authoritative provider
                view available to this evidence record.
              </div>
            )}
          </div>
        )}

        {activeTab === "provenance" && (
          <div className="space-y-5">
            <div className="grid gap-4 md:grid-cols-3">
              <Field
                label="Evidence Hash"
                value={
                  record.evidence_hash
                }
                mono
              />
              <Field
                label="Payload Hash"
                value={
                  record.payload_hash
                }
                mono
              />
              <Field
                label="Received At"
                value={readFirst(
                  [provenance],
                  ["received_at", "captured_at"],
                )}
                formatter={timestampFormatter}
              />
            </div>

            <JsonViewer value={provenance} />
          </div>
        )}

        {activeTab === "hashes" && (
          <div className="space-y-5">
            <div className="grid gap-5 md:grid-cols-2">
              {Object.entries(hashes).map(
                ([key, value]) => (
                  <Field
                    key={key}
                    label={titleForField(
                      key,
                    )}
                    value={value}
                    mono
                  />
                ),
              )}
            </div>

            {rawSummary && (
              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-5">
                <div className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
                  Registry Snapshot Summary
                </div>

                <div className="mt-4 grid gap-4 md:grid-cols-3">
                  {Object.entries(
                    rawSummary,
                  ).map(
                    ([key, value]) => (
                      <Field
                        key={key}
                        label={titleForField(
                          key,
                        )}
                        value={value}
                      />
                    ),
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}

export default function EvidenceDetailPage() {
  const { timezone: workspaceTimezone, locale: workspaceLocale, dateFormat: workspaceDateFormat } = useWorkspaceTime();
  const timestampFormatter = (value: unknown) =>
    formatTimestamp(value, workspaceTimezone, workspaceLocale, workspaceDateFormat);
  const params = useParams<{
    workspaceId: string;
    canonicalEvidenceId: string;
  }>();

  const router = useRouter();

  const workspaceId = Number(
    params.workspaceId,
  );

  const canonicalEvidenceId =
    decodeURIComponent(
      params.canonicalEvidenceId,
    );

  const [record, setRecord] =
    useState<V2EvidenceRegistryDetail | null>(
      null,
    );

  const [loading, setLoading] =
    useState(true);

  const [pageFailure, setPageFailure] =
    useState<EvidenceRegistryPageFailure | null>(null);

  const [pageFailureScope, setPageFailureScope] = useState<{
    workspaceId: number;
    canonicalEvidenceId: string;
  } | null>(null);

  const visiblePageFailure =
    pageFailureScope?.workspaceId === workspaceId &&
    pageFailureScope?.canonicalEvidenceId === canonicalEvidenceId
      ? pageFailure
      : null;

  const [validationNotice, setValidationNotice] =
    useState<string | null>(null);

  const [recordScope, setRecordScope] = useState<{
    workspaceId: number;
    canonicalEvidenceId: string;
  } | null>(null);

  const recordScopeRef = useRef<{
    workspaceId: number;
    canonicalEvidenceId: string;
  } | null>(null);

  const requestSequence = useRef(0);

  const hasCurrentRecord = Boolean(
    record &&
    recordScope?.workspaceId === workspaceId &&
    recordScope?.canonicalEvidenceId === canonicalEvidenceId
  );

  const visibleRecord = hasCurrentRecord ? record : null;

  const [showProvenance, setShowProvenance] =
    useState(false);

  const [copied, setCopied] =
    useState(false);

  const loadRecord = useCallback(async (
    targetWorkspaceId: number = workspaceId,
    targetEvidenceId: string = canonicalEvidenceId,
  ) => {
    const requestId = ++requestSequence.current;
    const priorScope = recordScopeRef.current;
    const sameRecordContext = Boolean(
      priorScope?.workspaceId === targetWorkspaceId &&
      priorScope?.canonicalEvidenceId === targetEvidenceId
    );

    setLoading(true);
    setValidationNotice(null);

    if (!sameRecordContext) {
      recordScopeRef.current = null;
      setRecordScope(null);
      setRecord(null);
      setPageFailure(null);
      setPageFailureScope(null);
    }

    try {
      const response = await api.getV2EvidenceRecord(
        targetWorkspaceId,
        targetEvidenceId,
      );

      if (requestId !== requestSequence.current) return;

      const responseMatchesRequestedScope = Boolean(
        response &&
        typeof response === "object" &&
        response.workspace_id === targetWorkspaceId &&
        response.canonical_evidence_id === targetEvidenceId
      );

      if (!responseMatchesRequestedScope) {
        recordScopeRef.current = null;
        setRecordScope(null);
        setRecord(null);
        setPageFailure({
          kind: "neutral",
          context: "The Evidence Registry returned a record that did not match the requested workspace and canonical evidence identifier. The record was withheld.",
        });
        setPageFailureScope({
          workspaceId: targetWorkspaceId,
          canonicalEvidenceId: targetEvidenceId,
        });
        return;
      }

      setRecord(response);
      const successfulScope = {
        workspaceId: targetWorkspaceId,
        canonicalEvidenceId: targetEvidenceId,
      };
      recordScopeRef.current = successfulScope;
      setRecordScope(successfulScope);
      setPageFailure(null);
      setPageFailureScope(null);
    } catch (err) {
      if (requestId !== requestSequence.current) return;

      console.error(err);
      const failure = resolveEvidenceRegistryPageFailure(err);
      setPageFailure(failure);
      setPageFailureScope({
        workspaceId: targetWorkspaceId,
        canonicalEvidenceId: targetEvidenceId,
      });

      if (failure.kind !== "service" || !sameRecordContext) {
        recordScopeRef.current = null;
        setRecordScope(null);
        setRecord(null);
      }
    } finally {
      if (requestId === requestSequence.current) {
        setLoading(false);
      }
    }
  }, [workspaceId, canonicalEvidenceId]);

  useEffect(() => {
    if (
      !Number.isFinite(workspaceId) ||
      workspaceId <= 0 ||
      !canonicalEvidenceId
    ) {
      requestSequence.current += 1;
      recordScopeRef.current = null;
      setRecordScope(null);
      setRecord(null);
      setPageFailure(null);
      setPageFailureScope(null);
      setValidationNotice("Invalid evidence record.");
      setLoading(false);
      return () => {
        requestSequence.current += 1;
      };
    }

    void loadRecord(workspaceId, canonicalEvidenceId);

    return () => {
      requestSequence.current += 1;
    };
  }, [
    workspaceId,
    canonicalEvidenceId,
    loadRecord,
  ]);

  const canonical =
    visibleRecord?.canonical_payload ?? null;

  const evidenceType =
    String(
      visibleRecord?.evidence_type ??
      (
        canonical &&
        typeof canonical.evidence_type === "string"
          ? canonical.evidence_type
          : ""
      ),
    ).toUpperCase();

  const provenance =
    visibleRecord?.provenance_payload ?? null;

  const canonicalRecord =
    canonical && typeof canonical === "object"
      ? canonical as UnknownRecord
      : null;

  const provenanceRecord =
    provenance && typeof provenance === "object"
      ? provenance as UnknownRecord
      : null;

  const synchronizedAt: string | null = useMemo(() => {
    if (
      canonicalRecord &&
      typeof canonicalRecord.synchronized_at === "string"
    ) {
      return canonicalRecord.synchronized_at;
    }

    const timing = canonicalRecord?.timing;

    if (
      timing &&
      typeof timing === "object" &&
      typeof (
        timing as UnknownRecord
      ).synchronized_at === "string"
    ) {
      return (
        timing as UnknownRecord
      ).synchronized_at as string;
    }

    return null;
  }, [canonicalRecord]);

  async function copyEvidenceId() {
    try {
      await navigator.clipboard.writeText(
        canonicalEvidenceId,
      );

      setCopied(true);

      window.setTimeout(
        () => setCopied(false),
        1500,
      );
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <Navbar workspaceId={workspaceId} />

      <main className="mx-auto max-w-7xl px-6 py-10">
        <div className="mb-8">
          <button
            type="button"
            onClick={() =>
              router.push(
                `/workspace/${workspaceId}/evidence-explorer`,
              )
            }
            className="mb-5 inline-flex items-center gap-2 text-sm font-medium text-slate-600 hover:text-slate-950"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to Evidence Explorer
          </button>

          <div className="text-[11px] font-semibold uppercase tracking-[0.2em] text-slate-400">
            Evidence Registry
          </div>

          <div className="mt-2 flex flex-wrap items-center justify-between gap-4">
            <div>
              <h1 className="text-4xl font-bold text-slate-950">
                Evidence Detail
              </h1>

              <div className="mt-3 flex flex-wrap items-center gap-3">
                <span className="rounded-lg bg-slate-100 px-3 py-1.5 font-mono text-xs text-slate-700">
                  {canonicalEvidenceId}
                </span>

                <button
                  type="button"
                  onClick={() =>
                    void copyEvidenceId()
                  }
                  className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
                >
                  <Copy className="h-3.5 w-3.5" />
                  {copied ? "Copied" : "Copy ID"}
                </button>
              </div>
            </div>

            <button
              type="button"
              onClick={() => void loadRecord()}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <RefreshCw className="h-4 w-4" />
              Refresh
            </button>
          </div>

          <p className="mt-4 max-w-4xl text-sm leading-6 text-slate-600">
            Authoritative V2 evidence record retrieved directly
            from the durable evidence registry. The semantic
            presentation below follows the canonical evidence
            contract for the evidence type.
          </p>
        </div>

        {visiblePageFailure?.kind === "authorization" && (
          <WorkspacePageStateBanner
            state={{ state: "authorization_restricted" }}
            context={visiblePageFailure.context}
          />
        )}

        {visiblePageFailure?.kind === "plan" && (
          <WorkspacePageStateBanner
            state={{ state: "plan_unavailable" }}
            context={visiblePageFailure.context}
          />
        )}

        {visiblePageFailure?.kind === "service" && (
          <WorkspacePageStateBanner
            state={{
              state: "service_unavailable",
              onRetry: () => void loadRecord(workspaceId, canonicalEvidenceId),
              nextStep: "Retry retrieving this evidence record.",
            }}
            context={visiblePageFailure.context}
          />
        )}

        {(visiblePageFailure?.kind === "configuration" || visiblePageFailure?.kind === "neutral") && (
          <div
            role="status"
            aria-live="polite"
            className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-sm text-slate-700"
          >
            <div className="font-semibold text-slate-900">Evidence record unavailable</div>
            <p className="mt-2 leading-6">{visiblePageFailure.context}</p>
          </div>
        )}

        {validationNotice && (
          <div role="status" aria-live="polite" className="rounded-2xl border border-slate-200 bg-slate-50 px-5 py-4 text-sm text-slate-700">
            {validationNotice}
          </div>
        )}

        {loading && !visibleRecord && (
          <div className="rounded-2xl border border-slate-200 bg-white p-16 text-center shadow-sm">
            <div className="text-lg font-semibold text-slate-700">
              Loading Evidence Record...
            </div>

            <div className="mt-2 text-sm text-slate-500">
              Retrieving the canonical evidence record.
            </div>
          </div>
        )}

        {visibleRecord && (
          <div className="space-y-6">
            <Section title="Registry Identity">
              <div className="grid gap-5 md:grid-cols-3">
                <Field
                  label="Evidence ID"
                  value={
                    visibleRecord.canonical_evidence_id
                  }
                  mono
                />

                <Field
                  label="Evidence Type"
                  value={
                    visibleRecord.evidence_type
                  }
                />

                <Field
                  label="Lifecycle"
                  value={visibleRecord.lifecycle}
                />

                <Field
                  label="Evidence Version"
                  value={
                    visibleRecord.evidence_version
                  }
                />

                <Field
                  label="Workspace ID"
                  value={visibleRecord.workspace_id}
                  mono
                />

                <Field
                  label="Provider ID"
                  value={visibleRecord.provider_id}
                  mono
                />
              </div>
            </Section>

            <Section title="Provider">
              <div className="grid gap-5 md:grid-cols-3">
                <Field
                  label="Provider"
                  value={
                    visibleRecord.provider.provider_name
                  }
                />

                <Field
                  label="Platform"
                  value={
                    visibleRecord.provider.provider_platform
                  }
                />

                <Field
                  label="Broker / Server"
                  value={
                    canonicalFieldValue(
                      "server_name",
                      visibleRecord,
                      canonicalRecord,
                      provenanceRecord,
                    )
                  }
                />

                <Field
                  label="Account"
                  value={
                    visibleRecord.provider.broker_account_id
                  }
                  mono
                />

                <Field
                  label="Account Name"
                  value={
                    visibleRecord.provider.broker_account_name
                  }
                />

                <Field
                  label="Environment / State"
                  value={
                    isInstitutionalSourceEvidence(visibleRecord, evidenceType, canonicalRecord, provenanceRecord)
                      ? institutionalEnvironmentState(visibleRecord, canonicalRecord, provenanceRecord)
                      : visibleRecord.provider.account_state
                  }
                />

                <Field
                  label="Currency"
                  value={
                    evidenceCurrencyValue(visibleRecord, canonicalRecord, provenanceRecord)
                  }
                />
              </div>
            </Section>

            <Section title="Synchronization">
              <div className="grid gap-5 md:grid-cols-3">
                <Field
                  label="Session"
                  value={
                    visibleRecord.synchronization_session
                  }
                  mono
                />

                <Field
                  label="Batch"
                  value={
                    visibleRecord.synchronization_batch
                  }
                  mono
                />

                <Field
                  label="Registered At"
                  value={
                    visibleRecord.registered_at_utc
                  }
                  formatter={timestampFormatter}
                />

                <Field
                  label="Synchronized At"
                  value={synchronizedAt}
                  formatter={timestampFormatter}
                />

                <Field
                  label="Registry Timezone"
                  value={
                    visibleRecord.registered_at_timezone
                  }
                />
              </div>
            </Section>

            {evidenceType === "CUSTOM" && (
              <Section title="Custom Evidence">
                <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-5">
                  <div className="text-sm font-semibold text-slate-900">
                    Provider-native custom evidence
                  </div>
                  <p className="mt-2 text-sm leading-6 text-slate-600">
                    This record contains provider-specific Activity Flex data that does not map to a dedicated canonical evidence class.
                    The fields below are shown exactly from the persisted canonical/provider metadata.
                  </p>
                </div>
              </Section>
            )}

            <EvidenceContractSections
              evidenceType={evidenceType}
              record={visibleRecord}
              canonical={canonicalRecord}
              provenance={provenanceRecord}
            />

            <ContractCompletenessSummary
              evidenceType={evidenceType}
              provenance={provenanceRecord}
            />

            <Section title="Integrity">
              <div className="grid gap-5 md:grid-cols-3">
                <Field
                  label="Evidence Hash"
                  value={
                    visibleRecord.evidence_hash
                  }
                  mono
                />

                <Field
                  label="Payload Hash"
                  value={
                    visibleRecord.payload_hash
                  }
                  mono
                />

                <Field
                  label="Evidence Version"
                  value={
                    visibleRecord.evidence_version
                  }
                />

                <Field
                  label="Payload Size"
                  value={
                    visibleRecord.evidence_payload_size !==
                    null
                      ? `${visibleRecord.evidence_payload_size} bytes`
                      : null
                  }
                />
              </div>
            </Section>

            {isRecord(canonicalRecord?.identity) && (
                <Section title="Canonical Identity">
                  <div className="grid gap-5 md:grid-cols-3">
                    <Field
                      label="Canonical Evidence ID"
                      value={readPath(
                        canonicalRecord,
                        "identity.canonical_evidence_id",
                      )}
                      mono
                    />

                    <Field
                      label="Evidence Hash"
                      value={readPath(
                        canonicalRecord,
                        "identity.evidence_hash",
                      )}
                      mono
                    />

                    <Field
                      label="Evidence Version"
                      value={readPath(
                        canonicalRecord,
                        "identity.evidence_version",
                      )}
                    />
                  </div>
                </Section>
              )}

            {visibleRecord.advanced_lineage_available === false ? (
              <section className="rounded-2xl border border-slate-200 bg-slate-50 p-6">
                <h2 className="text-sm font-semibold uppercase tracking-[0.14em] text-slate-700">
                  Advanced provenance and lineage
                </h2>
                <p className="mt-2 text-sm leading-6 text-slate-600">
                  The registry record and its canonical evidence remain available. Detailed source lineage, provenance references and chain-of-custody context require the workspace&apos;s advanced lineage entitlement.
                </p>
              </section>
            ) : (
              <>
            <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
              <button
                type="button"
                onClick={() =>
                  setShowProvenance(
                    (value) => !value,
                  )
                }
                className="flex w-full items-center justify-between px-6 py-4 text-left"
              >
                <div>
                  <h2 className="text-sm font-semibold uppercase tracking-[0.14em] text-slate-500">
                    Provenance & Lineage
                  </h2>

                  <p className="mt-1 text-xs leading-5 text-slate-500">
                    Institutional source authority, native identity,
                    acquisition lineage, synchronization, integrity
                    and evidence-quality state.
                  </p>
                </div>

                {showProvenance ? (
                  <ChevronDown className="h-5 w-5 text-slate-400" />
                ) : (
                  <ChevronRight className="h-5 w-5 text-slate-400" />
                )}
              </button>

              {showProvenance && (
                <div className="border-t border-slate-200 p-6">
                  <ProvenanceDashboard
                    record={visibleRecord}
                    provenance={provenanceRecord}
                    canonical={canonicalRecord}
                    synchronizedAt={synchronizedAt}
                  />
                </div>
              )}
            </section>

            <ForensicPayloadViewer
              canonical={canonicalRecord}
              provenance={provenanceRecord}
              record={visibleRecord}
            />
              </>
            )}
          </div>
        )}
      </main>
    </div>
  );
}
