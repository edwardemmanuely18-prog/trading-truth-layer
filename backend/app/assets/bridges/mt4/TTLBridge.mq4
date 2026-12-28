#property strict

// These values are populated by TTL in the personalized per-connection download.
// Do not use a generic endpoint or shared bridge credential.
input string BridgeURL = "";

input string Environment = "";

input string BridgeToken = "";

input string WorkspaceId = "";

input string ConnectionId = "";

// Human-readable label only. ConnectionId above is the immutable TTL record key.
input string ConnectionName = "";

// MT4 remains responsible for broker authentication. This Expert Advisor only
// reads the already-authenticated terminal session and sends read-only evidence.
// Add the TTL HTTPS origin shown in the setup instructions to MT4's WebRequest allowlist.


input int HeartbeatSeconds = 15;

input int PollSeconds = 1;


// Terminal-side command delivery uses a long-poll HTTP request. The client
// retry interval is only the short gap after a long-poll returns with no command.
#define TTL_MIN_HEARTBEAT_SECONDS 15
#define TTL_MIN_POLL_SECONDS 1


string g_session_id = "";


uint g_last_heartbeat_ms = 0;

uint g_last_poll_ms = 0;


string JsonEscape(string value)
{
   StringReplace(value, "\\", "\\\\");
   StringReplace(value, "\"", "\\\"");
   StringReplace(value, "\r", "\\r");
   StringReplace(value, "\n", "\\n");

   return value;
}


string NewRequestId()
{
   return IntegerToString(
      GetTickCount()
   )
   + "-"
   + IntegerToString(
      MathRand()
   );
}


bool HttpPost(
   string url,
   string payload,
   string &response
)
{
   char data[];
   char result[];
   string result_headers;

   ArrayResize(
      data,
      StringToCharArray(
         payload,
         data,
         0,
         WHOLE_ARRAY,
         CP_UTF8
      ) - 1
   );

   string headers =
      "Content-Type: application/json\r\n";

   if(
      StringLen(BridgeToken) > 0
   )
   {
      headers +=
         "Authorization: Bearer "
         + BridgeToken
         + "\r\n";
   }

   ResetLastError();

   int status =
      WebRequest(
         "POST",
         url,
         headers,
         10000,
         data,
         result,
         result_headers
      );

   if(status == -1)
   {
      Print(
         "[TTL MT4 BRIDGE] WebRequest failed. Error=",
         GetLastError()
      );

      return false;
   }

   response =
      CharArrayToString(
         result,
         0,
         ArraySize(result),
         CP_UTF8
      );
   if(
      status < 200
      ||
      status >= 300
      ||
       StringFind(response, "\"ok\":false") >= 0
   )
   {
      Print(
         "[TTL MT4 BRIDGE] Request rejected. HTTP=",
         status,
         " response=",
         response
      );
      return false;
   }

   Print(
      "[TTL MT4 BRIDGE] HTTP=",
      status
   );

   return true;
}


string JsonStringValue(
   string json,
   string key
)
{
   string pattern =
      "\"" + key + "\":\"";

   int start =
      StringFind(
         json,
         pattern
      );

   if(start < 0)
      return "";

   start += StringLen(pattern);

   int end =
      StringFind(
         json,
         "\"",
         start
      );

   if(end < 0)
      return "";

   return StringSubstr(
      json,
      start,
      end - start
   );
}


string JsonObjectValue(
   string json,
   string key
)
{
   string pattern =
      "\"" + key + "\":{";

   int start =
      StringFind(
         json,
         pattern
      );

   if(start < 0)
      return "";

   start += StringLen(pattern) - 1;

   int depth = 0;
   bool in_string = false;

   for(
      int i = start;
      i < StringLen(json);
      i++
   )
   {
      string c =
         StringSubstr(
            json,
            i,
            1
         );

      if(c == "\"")
      {
         if(
            i == 0
            ||
            StringSubstr(
               json,
               i - 1,
               1
            ) != "\\"
         )
         {
            in_string =
               !in_string;
         }
      }

      if(in_string)
         continue;

      if(c == "{")
         depth++;

      if(c == "}")
      {
         depth--;

         if(depth == 0)
         {
            return StringSubstr(
               json,
               start,
               i - start + 1
            );
         }
      }
   }

   return "";
}


string ResponseDataObject(
   string response
)
{
   return JsonObjectValue(
      response,
      "data"
   );
}


bool SendHeartbeat()
{
   string request_id =
      NewRequestId();

   string payload =
      "{"
      "\"account\":\""
      + JsonEscape(
         IntegerToString(
            AccountNumber()
         )
      )
      + "\","
      "\"server\":\""
      + JsonEscape(
         AccountServer()
      )
      + "\","
      "\"environment\":\""
      + JsonEscape(
         Environment
      )
      + "\","
      "\"terminal\":\""
      + JsonEscape(
         TerminalCompany()
      )
      + "\","
      "\"terminal_build\":\""
      + IntegerToString(
         (int)TerminalInfoInteger(
            TERMINAL_BUILD
         )
      )
      + "\","
      "\"terminal_path\":\""
      + JsonEscape(
         TerminalPath()
      )
      + "\""
      "}";

   string message =
      "{"
      "\"protocol_version\":\"1.0\","
      "\"bridge_version\":\"1.0\","
      "\"role\":\"terminal\","
      "\"workspace_id\":\""
      + JsonEscape(WorkspaceId)
      + "\","
      "\"connection_id\":\""
      + JsonEscape(ConnectionId)
      + "\","
      "\"request_id\":\""
      + request_id
      + "\","
      "\"operation\":\"heartbeat\","
      "\"session_id\":"
      + (
         StringLen(g_session_id) > 0
         ? "\"" + g_session_id + "\""
         : "null"
      )
      + ","
      "\"payload\":"
      + payload
      + "}";

   string response;

   if(
      !HttpPost(
         BridgeURL,
         message,
         response
      )
   )
   {
      return false;
   }

   string data =
      ResponseDataObject(
         response
      );

   string session =
      JsonStringValue(
         data,
         "session_id"
      );

   if(
      StringLen(session) > 0
   )
   {
      g_session_id = session;

      Print(
         "[TTL MT4 BRIDGE] Session established: ",
         g_session_id
      );
   }

   return true;
}


bool SendResponse(
   string request_id,
   string operation,
   string data
)
{
   string payload =
      "{"
      "\"request_id\":\""
      + request_id
      + "\","
      "\"operation\":\""
      + JsonEscape(
         operation
      )
      + "\","
      "\"ok\":true,"
      "\"data\":"
      + data
      + ","
      "\"error\":null"
      "}";

   string message =
      "{"
      "\"protocol_version\":\"1.0\","
      "\"bridge_version\":\"1.0\","
      "\"role\":\"terminal\","
      "\"workspace_id\":\""
      + JsonEscape(WorkspaceId)
      + "\","
      "\"connection_id\":\""
      + JsonEscape(ConnectionId)
      + "\","
      "\"request_id\":\""
      + NewRequestId()
      + "\","
      "\"operation\":\"response\","
      "\"session_id\":\""
      + JsonEscape(
         g_session_id
      )
      + "\","
      "\"payload\":"
      + payload
      + "}";

   string response;

   return HttpPost(
      BridgeURL,
      message,
      response
   );
}


string TerminalData()
{
   return
      "{"
      "\"terminal_name\":\""
      + JsonEscape(
         TerminalCompany()
      )
      + "\","
      "\"platform_build\":"
      + IntegerToString(
         (int)TerminalInfoInteger(
            TERMINAL_BUILD
         )
      )
      + ","
      "\"executable_path\":\""
      + JsonEscape(
         TerminalPath()
      )
      + "\","
      "\"operating_system\":\"Windows\","
      "\"architecture\":\"x86/x64\","
      "\"language\":\""
      + JsonEscape(
         TerminalInfoString(
            TERMINAL_LANGUAGE
         )
      )
      + "\""
      "}";
}


string UserData()
{
   return
      "{"
      "\"user_id\":\""
      + IntegerToString(
         AccountNumber()
      )
      + "\","
      "\"login\":\""
      + IntegerToString(
         AccountNumber()
      )
      + "\","
      "\"display_name\":\""
      + JsonEscape(
         AccountName()
      )
      + "\""
      "}";
}


string BrokerData()
{
   return
      "{"
      "\"broker_id\":\""
      + JsonEscape(
         AccountCompany()
      )
      + "\","
      "\"broker_name\":\""
      + JsonEscape(
         AccountCompany()
      )
      + "\""
      "}";
}


string ServerData()
{
   return
      "{"
      "\"server_name\":\""
      + JsonEscape(
         AccountServer()
      )
      + "\","
      "\"server_address\":\""
      + JsonEscape(
         AccountServer()
      )
      + "\""
      "}";
}


string AccountData()
{
   return
      "{"
      "\"broker_account_id\":\""
      + IntegerToString(
         AccountNumber()
      )
      + "\","
      "\"account_name\":\""
      + JsonEscape(
         AccountName()
      )
      + "\","
      "\"account_type\":\""
      + IntegerToString(
         IsDemo()
         ? 0
         : 2
      )
      + "\","
      "\"account_state\":\""
      + (
         IsDemo()
         ? "demo"
         : "live"
      )
      + "\","
      "\"currency\":\""
      + JsonEscape(
         AccountCurrency()
      )
      + "\","
      "\"leverage\":"
      + IntegerToString(
         AccountLeverage()
      )
      + ","
      "\"trading_enabled\":"
      + (
         IsTradeAllowed()
         ? "true"
         : "false"
      )
      + "}"
      ;
}


string FinancialData()
{
   return
      "{"
      "\"balance\":"
      + DoubleToString(
         AccountBalance(),
         2
      )
      + ","
      "\"equity\":"
      + DoubleToString(
         AccountEquity(),
         2
      )
      + ","
      "\"margin\":"
      + DoubleToString(
         AccountMargin(),
         2
      )
      + ","
      "\"buying_power\":"
      + DoubleToString(
         AccountFreeMargin(),
         2
      )
      + "}";
}


string SymbolsData()
{
   string result = "[";
   bool first = true;

   int total =
      SymbolsTotal(true);

   for(
      int i = 0;
      i < total;
      i++
   )
   {
      string symbol =
         SymbolName(
            i,
            true
         );

      if(
         StringLen(symbol) == 0
      )
         continue;

      if(!first)
         result += ",";

      first = false;

      result +=
         "{"
         "\"name\":\""
         + JsonEscape(symbol)
         + "\","
         "\"digits\":"
         + IntegerToString(
            (int)MarketInfo(
               symbol,
               MODE_DIGITS
            )
         )
         + ","
         "\"point\":"
         + DoubleToString(
            MarketInfo(
               symbol,
               MODE_POINT
            ),
            10
         )
         + ","
         "\"trade_contract_size\":"
         + DoubleToString(
            MarketInfo(
               symbol,
               MODE_LOTSIZE
            ),
            4
         )
         + ","
         "\"trade_tick_size\":"
         + DoubleToString(
            MarketInfo(
               symbol,
               MODE_TICKSIZE
            ),
            10
         )
         + ","
         "\"trade_tick_value\":"
         + DoubleToString(
            MarketInfo(
               symbol,
               MODE_TICKVALUE
            ),
            8
         )
         + ","
         "\"volume_min\":"
         + DoubleToString(
            MarketInfo(
               symbol,
               MODE_MINLOT
            ),
            4
         )
         + ","
         "\"volume_max\":"
         + DoubleToString(
            MarketInfo(
               symbol,
               MODE_MAXLOT
            ),
            4
         )
         + ","
         "\"volume_step\":"
         + DoubleToString(
            MarketInfo(
               symbol,
               MODE_LOTSTEP
            ),
            4
         )
         + "}";
   }

   result += "]";

   return result;
}


string PricesData()
{
   string result = "[";
   bool first = true;

   int total =
      SymbolsTotal(true);

   for(
      int i = 0;
      i < total;
      i++
   )
   {
      string symbol =
         SymbolName(
            i,
            true
         );

      if(
         StringLen(symbol) == 0
      )
         continue;

      double bid =
         MarketInfo(
            symbol,
            MODE_BID
         );

      double ask =
         MarketInfo(
            symbol,
            MODE_ASK
         );

      if(!first)
         result += ",";

      first = false;

      result +=
         "{"
         "\"name\":\""
         + JsonEscape(symbol)
         + "\","
         "\"time\":"
         + IntegerToString(
            (int)TimeCurrent()
         )
         + ","
         "\"bid\":"
         + DoubleToString(
            bid,
            10
         )
         + ","
         "\"ask\":"
         + DoubleToString(
            ask,
            10
         )
         + ","
         "\"last\":"
         + DoubleToString(
            MarketInfo(
               symbol,
               MODE_BID
            ),
            10
         )
         + "}";
   }

   result += "]";

   return result;
}


string OrdersData()
{
   string result = "[";
   bool first = true;

   int total =
      OrdersTotal();

   for(
      int i = 0;
      i < total;
      i++
   )
   {
      if(
         !OrderSelect(
            i,
            SELECT_BY_POS,
            MODE_TRADES
         )
      )
         continue;

      if(!first)
         result += ",";

      first = false;

      result +=
         "{"
         "\"order_id\":\""
         + IntegerToString(
            OrderTicket()
         )
         + "\","
         "\"symbol\":\""
         + JsonEscape(
            OrderSymbol()
         )
         + "\","
         "\"volume_initial\":"
         + DoubleToString(
            OrderLots(),
            4
         )
         + ","
         "\"volume_current\":"
         + DoubleToString(
            OrderLots(),
            4
         )
         + ","
         "\"order_type\":"
         + IntegerToString(
            OrderType()
         )
         + ","
         "\"price_open\":"
         + DoubleToString(
            OrderOpenPrice(),
            10
         )
         + ","
         "\"price_current\":"
         + DoubleToString(
            OrderClosePrice(),
            10
         )
         + ","
         "\"stop_loss\":"
         + DoubleToString(
            OrderStopLoss(),
            10
         )
         + ","
         "\"take_profit\":"
         + DoubleToString(
            OrderTakeProfit(),
            10
         )
         + ","
         "\"comment\":\""
         + JsonEscape(
            OrderComment()
         )
         + "\","
         "\"time\":"
         + IntegerToString(
            (int)OrderOpenTime()
         )
         + "}";
   }

   result += "]";

   return result;
}


string PositionsData()
{
   string result = "[";
   bool first = true;

   int total =
      OrdersTotal();

   for(
      int i = 0;
      i < total;
      i++
   )
   {
      if(
         !OrderSelect(
            i,
            SELECT_BY_POS,
            MODE_TRADES
         )
      )
         continue;

      int type =
         OrderType();

      if(
         type != OP_BUY
         &&
         type != OP_SELL
      )
         continue;

      if(!first)
         result += ",";

      first = false;

      result +=
         "{"
         "\"position_id\":\""
         + IntegerToString(
            OrderTicket()
         )
         + "\","
         "\"broker_position_id\":\""
         + IntegerToString(
            OrderTicket()
         )
         + "\","
         "\"side\":\""
         + (
            type == OP_BUY
            ? "buy"
            : "sell"
         )
         + "\","
         "\"symbol\":\""
         + JsonEscape(
            OrderSymbol()
         )
         + "\","
         "\"volume\":"
         + DoubleToString(
            OrderLots(),
            4
         )
         + ","
         "\"open_price\":"
         + DoubleToString(
            OrderOpenPrice(),
            10
         )
         + ","
         "\"current_price\":"
         + DoubleToString(
            MarketInfo(
               OrderSymbol(),
               type == OP_BUY
               ? MODE_BID
               : MODE_ASK
            ),
            10
         )
         + ","
         "\"stop_loss\":"
         + DoubleToString(
            OrderStopLoss(),
            10
         )
         + ","
         "\"take_profit\":"
         + DoubleToString(
            OrderTakeProfit(),
            10
         )
         + ","
         "\"unrealized_pnl\":"
         + DoubleToString(
            OrderProfit(),
            2
         )
         + ","
         "\"overnight_swap\":"
         + DoubleToString(
            OrderSwap(),
            2
         )
         + ","
         "\"comment\":\""
         + JsonEscape(
            OrderComment()
         )
         + "\","
         "\"time\":"
         + IntegerToString(
            (int)OrderOpenTime()
         )
         + "}";
   }

   result += "]";

   return result;
}


string HistoryData()
{
   string result = "[";
   bool first = true;

   int total =
      OrdersHistoryTotal();

   for(
      int i = 0;
      i < total;
      i++
   )
   {
      if(
         !OrderSelect(
            i,
            SELECT_BY_POS,
            MODE_HISTORY
         )
      )
         continue;

      if(!first)
         result += ",";

      first = false;

      result +=
         "{"
         "\"order_id\":\""
         + IntegerToString(
            OrderTicket()
         )
         + "\","
         "\"symbol\":\""
         + JsonEscape(
            OrderSymbol()
         )
         + "\","
         "\"order_type\":"
         + IntegerToString(
            OrderType()
         )
         + ","
         "\"volume\":"
         + DoubleToString(
            OrderLots(),
            4
         )
         + ","
         "\"open_price\":"
         + DoubleToString(
            OrderOpenPrice(),
            10
         )
         + ","
         "\"close_price\":"
         + DoubleToString(
            OrderClosePrice(),
            10
         )
         + ","
         "\"profit\":"
         + DoubleToString(
            OrderProfit(),
            2
         )
         + ","
         "\"commission\":"
         + DoubleToString(
            OrderCommission(),
            2
         )
         + ","
         "\"swap\":"
         + DoubleToString(
            OrderSwap(),
            2
         )
         + ","
         "\"open_time\":"
         + IntegerToString(
            (int)OrderOpenTime()
         )
         + ","
         "\"close_time\":"
         + IntegerToString(
            (int)OrderCloseTime()
         )
         + ","
         "\"comment\":\""
         + JsonEscape(
            OrderComment()
         )
         + "\""
         "}";
   }

   result += "]";

   return result;
}


string ExecuteOperation(
   string operation
)
{
   if(operation == "handshake")
   {
      return
         "{"
         "\"session_id\":\""
         + JsonEscape(
            g_session_id
         )
         + "\","
         "\"account\":\""
         + IntegerToString(
            AccountNumber()
         )
         + "\","
         "\"server\":\""
         + JsonEscape(
            AccountServer()
         )
         + "\","
         "\"terminal\":\""
         + JsonEscape(
            TerminalCompany()
         )
         + "\","
         "\"terminal_build\":"
         + IntegerToString(
            (int)TerminalInfoInteger(
               TERMINAL_BUILD
            )
         )
         + "}";
   }

   if(operation == "heartbeat")
   {
      return
         "{"
         "\"session_id\":\""
         + JsonEscape(
            g_session_id
         )
         + "\","
         "\"connected\":true"
         "}";
   }

   if(operation == "terminal")
      return TerminalData();

   if(operation == "user")
      return UserData();

   if(operation == "broker")
      return BrokerData();

   if(operation == "server")
      return ServerData();

   if(operation == "account")
      return AccountData();

   if(operation == "financial")
      return FinancialData();

   if(operation == "symbols")
      return SymbolsData();

   if(operation == "prices")
      return PricesData();

   if(operation == "orders")
      return OrdersData();

   if(operation == "positions")
      return PositionsData();

   if(operation == "history")
      return HistoryData();

   if(operation == "executions")
      return "[]";

   if(operation == "deals")
      return "[]";

   if(operation == "trades")
      return "[]";

   if(operation == "activity")
      return "[]";

   return "{}";
}


void PollBridge()
{
   if(
      StringLen(g_session_id) == 0
   )
   {
      return;
   }

   string request_id =
      NewRequestId();

   string message =
      "{"
      "\"protocol_version\":\"1.0\","
      "\"bridge_version\":\"1.0\","
      "\"role\":\"terminal\","
      "\"workspace_id\":\""
      + JsonEscape(WorkspaceId)
      + "\","
      "\"connection_id\":\""
      + JsonEscape(ConnectionId)
      + "\","
      "\"request_id\":\""
      + request_id
      + "\","
      "\"operation\":\"poll\","
      "\"session_id\":\""
      + JsonEscape(
         g_session_id
      )
      + "\","
      "\"payload\":{}"
      "}";

   string response;

   if(
      !HttpPost(
         BridgeURL,
         message,
         response
      )
   )
   {
      return;
   }

   string data =
      ResponseDataObject(
         response
      );

   if(
      StringLen(data) == 0
      ||
      data == "null"
   )
   {
      return;
   }

   string command_request_id =
      JsonStringValue(
         data,
         "request_id"
      );

   string operation =
      JsonStringValue(
         data,
         "operation"
      );

   if(
      StringLen(command_request_id) == 0
      ||
      StringLen(operation) == 0
   )
   {
      return;
   }

   string result =
      ExecuteOperation(
         operation
      );

   SendResponse(
      command_request_id,
      operation,
      result
   );
}


int OnInit()
{
     if(
        StringLen(BridgeURL) == 0
        || StringLen(BridgeToken) < 32
        || StringLen(WorkspaceId) == 0
        || StringLen(ConnectionId) == 0
        || (Environment != "development" && Environment != "production")
     )
     {
        Print("[TTL MT4 BRIDGE] Setup is incomplete. Download the personalized EA from the matching TTL Provider Connection.");
        return INIT_PARAMETERS_INCORRECT;
     }

     if(StringFind(BridgeURL, "https://") != 0)
     {
        Print("[TTL MT4 BRIDGE] The configured bridge endpoint must use HTTPS.");
        return INIT_PARAMETERS_INCORRECT;
     }

    MathSrand(
       GetTickCount()
    );

    int effective_heartbeat_seconds =
       MathMax(
          TTL_MIN_HEARTBEAT_SECONDS,
          HeartbeatSeconds
       );

    int effective_poll_seconds =
       MathMax(
          TTL_MIN_POLL_SECONDS,
          PollSeconds
       );

    Print(
       "[TTL MT4 BRIDGE] Starting connection=",
       (
          StringLen(ConnectionName) > 0
          ? ConnectionName
          : ConnectionId
       ),
       " environment=",
       Environment,
       " heartbeat=",
       effective_heartbeat_seconds,
       "s poll=",
       effective_poll_seconds,
       "s"
    );

    // Run a 1-second scheduler. Network command delivery is implemented as
    // server-side long-polling, so an idle terminal does not POST every 3s.
    EventSetTimer(1);

    // Establish the rendezvous session immediately.
    SendHeartbeat();

    uint now =
       GetTickCount();

    g_last_heartbeat_ms =
       now;

    g_last_poll_ms =
       now;

    return INIT_SUCCEEDED;
}


void OnDeinit(
   const int reason
)
{
   EventKillTimer();

   Print(
      "[TTL MT4 BRIDGE] Stopped. reason=",
      reason
   );
}


void OnTimer()
{
    uint now =
       GetTickCount();

    uint heartbeat_interval_ms =
       (uint)MathMax(
          TTL_MIN_HEARTBEAT_SECONDS,
          HeartbeatSeconds
       ) * 1000;

    uint poll_interval_ms =
       (uint)MathMax(
          TTL_MIN_POLL_SECONDS,
          PollSeconds
       ) * 1000;

    // ---------------------------------------------------------
    // Heartbeat
    // ---------------------------------------------------------

    if(
       (uint)(now - g_last_heartbeat_ms)
       >=
       heartbeat_interval_ms
    )
    {
        // Advance the schedule on every attempt, including failures.
        // A failed request must not retrigger every scheduler tick.
        g_last_heartbeat_ms =
           now;

        SendHeartbeat();
    }

    // ---------------------------------------------------------
    // Rendezvous polling
    // ---------------------------------------------------------

    if(
       (uint)(now - g_last_poll_ms)
       >=
       poll_interval_ms
    )
    {
        // Long-poll blocks the HTTP request on the server until a command
        // arrives or the server-side poll timeout expires. After it returns,
        // schedule the next retry from the current clock so a long-poll does
        // not immediately trigger another request.
        PollBridge();
        g_last_poll_ms = GetTickCount();
    }
}