#property strict
#property version "1.0"
#property description "Trading Truth Layer read-only MetaTrader 5 evidence bridge"

input string BridgeURL = "";
input string Environment = "";
input string BridgeToken = "";
input string WorkspaceId = "";
input string ConnectionId = "";
input string ConnectionName = "";
input int HeartbeatSeconds = 15;
input int PollSeconds = 1;

#define TTL_MIN_HEARTBEAT_SECONDS 15
#define TTL_MIN_POLL_SECONDS 1

string g_session_id = "";
uint g_last_heartbeat_ms = 0;
uint g_last_poll_ms = 0;

string JsonQuote(const string value)
{
   string escaped=value;
   StringReplace(escaped,"\\","\\\\");
   StringReplace(escaped,"\"","\\\"");
   StringReplace(escaped,"\r","\\r");
   StringReplace(escaped,"\n","\\n");
   return "\""+escaped+"\"";
}

string NewRequestId()
{
   return IntegerToString((int)GetTickCount())+"-"+IntegerToString(MathRand());
}

bool HttpPost(const string payload,string &response)
{
   char data[],result[];
   string response_headers;
   int size=StringToCharArray(payload,data,0,WHOLE_ARRAY,CP_UTF8);
   if(size>0) ArrayResize(data,size-1);
   string headers="Content-Type: application/json\r\nAuthorization: Bearer "+BridgeToken+"\r\n";
   ResetLastError();
   int status=WebRequest("POST",BridgeURL,headers,10000,data,result,response_headers);
   if(status==-1)
   {
      Print("[TTL MT5 BRIDGE] WebRequest failed. Error=",GetLastError());
      return false;
   }
   response=CharArrayToString(result,0,ArraySize(result),CP_UTF8);
   if(status<200 || status>=300 || StringFind(response,"\"ok\":false")>=0)
   {
      Print("[TTL MT5 BRIDGE] Request rejected. HTTP=",status);
      return false;
   }
   return true;
}

string JsonStringValue(const string json,const string key)
{
   string pattern=JsonQuote(key)+":";
   int start=StringFind(json,pattern);
   if(start<0) return "";
   start+=StringLen(pattern);
   while(start<StringLen(json) && StringGetCharacter(json,start)<=32) start++;
   if(StringSubstr(json,start,1)!="\"") return "";
   start++;
   int end=start;
   bool escaped=false;
   while(end<StringLen(json))
   {
      string ch=StringSubstr(json,end,1);
      if(ch=="\"" && !escaped) break;
      if(ch=="\\" && !escaped) escaped=true;
      else escaped=false;
      end++;
   }
   if(end>=StringLen(json)) return "";
   return StringSubstr(json,start,end-start);
}

string JsonValue(const string json,const string key)
{
   string pattern=JsonQuote(key)+":";
   int start=StringFind(json,pattern);
   if(start<0) return "";
   start+=StringLen(pattern);
   while(start<StringLen(json) && StringGetCharacter(json,start)<=32) start++;
   if(start>=StringLen(json)) return "";
   string first=StringSubstr(json,start,1);
   if(first=="\"" || first=="{" || first=="[")
   {
      int depth=0; bool quoted=false; bool escaped=false;
      for(int i=start;i<StringLen(json);i++)
      {
         string ch=StringSubstr(json,i,1);
         if(ch=="\"" && !escaped) quoted=!quoted;
         if(ch=="\\" && !escaped) escaped=true; else escaped=false;
         if(quoted) continue;
         if(ch=="{" || ch=="[") depth++;
         if(ch=="}" || ch=="]")
         {
            depth--;
            if(depth==0) return StringSubstr(json,start,i-start+1);
         }
      }
      return "";
   }
   int end=start;
   while(end<StringLen(json) && StringSubstr(json,end,1)!="," && StringSubstr(json,end,1)!="}") end++;
   string value=StringSubstr(json,start,end-start);
   StringTrimLeft(value);
   StringTrimRight(value);
   return value;
}

string ResponseData(const string response)
{
   return JsonValue(response,"data");
}

string TerminalData()
{
   return "{"+JsonQuote("terminal_name")+":"+JsonQuote(AccountInfoString(ACCOUNT_COMPANY))+
      ","+JsonQuote("platform_build")+":"+IntegerToString((int)TerminalInfoInteger(TERMINAL_BUILD))+
      ","+JsonQuote("executable_path")+":"+JsonQuote(TerminalInfoString(TERMINAL_PATH))+
      ","+JsonQuote("operating_system")+":"+JsonQuote("Windows")+
      ","+JsonQuote("language")+":"+JsonQuote(TerminalInfoString(TERMINAL_LANGUAGE))+"}";
}

string UserData()
{
   string login=IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN));
   return "{"+JsonQuote("user_id")+":"+JsonQuote(login)+","+JsonQuote("login")+":"+JsonQuote(login)+
      ","+JsonQuote("display_name")+":"+JsonQuote(AccountInfoString(ACCOUNT_NAME))+"}";
}

string BrokerData()
{
   return "{"+JsonQuote("broker_name")+":"+JsonQuote(AccountInfoString(ACCOUNT_COMPANY))+"}";
}

string ServerData()
{
   return "{"+JsonQuote("server_name")+":"+JsonQuote(AccountInfoString(ACCOUNT_SERVER))+"}";
}

string DetectedEnvironment()
{
   ENUM_ACCOUNT_TRADE_MODE mode=(ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE);
   if(mode==ACCOUNT_TRADE_MODE_REAL) return "production";
   if(mode==ACCOUNT_TRADE_MODE_DEMO) return "development";
   return "contest";
}

string AccountData()
{
   ENUM_ACCOUNT_TRADE_MODE mode=(ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE);
   string state=(mode==ACCOUNT_TRADE_MODE_REAL ? "live" : mode==ACCOUNT_TRADE_MODE_DEMO ? "demo" : "contest");
   return "{"+JsonQuote("broker_account_id")+":"+JsonQuote(IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN)))+
      ","+JsonQuote("account_name")+":"+JsonQuote(AccountInfoString(ACCOUNT_NAME))+
      ","+JsonQuote("account_type")+":"+IntegerToString((int)mode)+
      ","+JsonQuote("account_state")+":"+JsonQuote(state)+
      ","+JsonQuote("currency")+":"+JsonQuote(AccountInfoString(ACCOUNT_CURRENCY))+
      ","+JsonQuote("leverage")+":"+IntegerToString((long)AccountInfoInteger(ACCOUNT_LEVERAGE))+
      ","+JsonQuote("trading_enabled")+":"+((bool)AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) ? "true" : "false")+
      ","+JsonQuote("margin_mode")+":"+IntegerToString((int)AccountInfoInteger(ACCOUNT_MARGIN_MODE))+"}";
}

string FinancialData()
{
   return "{"+JsonQuote("balance")+":"+DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE),2)+
      ","+JsonQuote("equity")+":"+DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY),2)+
      ","+JsonQuote("margin")+":"+DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN),2)+
      ","+JsonQuote("buying_power")+":"+DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_FREE),2)+"}";
}

string SymbolsData()
{
   string out="["; bool first=true;
   for(int i=0;i<SymbolsTotal(true);i++)
   {
      string symbol=SymbolName(i,true); if(symbol=="") continue;
      double point=0,contract=0,tick_size=0,tick_value=0,volume_min=0,volume_max=0,volume_step=0;
      long digits=0;
      SymbolInfoDouble(symbol,SYMBOL_POINT,point);
      SymbolInfoDouble(symbol,SYMBOL_TRADE_CONTRACT_SIZE,contract);
      SymbolInfoDouble(symbol,SYMBOL_TRADE_TICK_SIZE,tick_size);
      SymbolInfoDouble(symbol,SYMBOL_TRADE_TICK_VALUE,tick_value);
      SymbolInfoDouble(symbol,SYMBOL_VOLUME_MIN,volume_min);
      SymbolInfoDouble(symbol,SYMBOL_VOLUME_MAX,volume_max);
      SymbolInfoDouble(symbol,SYMBOL_VOLUME_STEP,volume_step);
      SymbolInfoInteger(symbol,SYMBOL_DIGITS,digits);
      if(!first) out+=",";
      first=false;
      out+="{"+JsonQuote("name")+":"+JsonQuote(symbol)+","+JsonQuote("digits")+":"+IntegerToString(digits)+
         ","+JsonQuote("point")+":"+DoubleToString(point,10)+","+JsonQuote("trade_contract_size")+":"+DoubleToString(contract,4)+
         ","+JsonQuote("trade_tick_size")+":"+DoubleToString(tick_size,10)+","+JsonQuote("trade_tick_value")+":"+DoubleToString(tick_value,8)+
         ","+JsonQuote("volume_min")+":"+DoubleToString(volume_min,4)+","+JsonQuote("volume_max")+":"+DoubleToString(volume_max,4)+
         ","+JsonQuote("volume_step")+":"+DoubleToString(volume_step,4)+"}";
   }
   return out+"]";
}

string PricesData()
{
   string out="["; bool first=true;
   for(int i=0;i<SymbolsTotal(true);i++)
   {
      string symbol=SymbolName(i,true); if(symbol=="") continue;
      MqlTick tick; if(!SymbolInfoTick(symbol,tick)) continue;
      if(!first) out+=",";
      first=false;
      out+="{"+JsonQuote("name")+":"+JsonQuote(symbol)+","+JsonQuote("time")+":"+IntegerToString((long)tick.time)+
         ","+JsonQuote("bid")+":"+DoubleToString(tick.bid,10)+","+JsonQuote("ask")+":"+DoubleToString(tick.ask,10)+
         ","+JsonQuote("last")+":"+DoubleToString(tick.last,10)+"}";
   }
   return out+"]";
}

string OrdersData()
{
   string out="["; bool first=true;
   for(int i=0;i<OrdersTotal();i++)
   {
      ulong ticket=OrderGetTicket(i); if(ticket==0) continue;
      ENUM_ORDER_TYPE type=(ENUM_ORDER_TYPE)OrderGetInteger(ORDER_TYPE);
      if(!first) out+=",";
      first=false;
      out+="{"+JsonQuote("order_id")+":"+JsonQuote(IntegerToString((long)ticket))+
         ","+JsonQuote("symbol")+":"+JsonQuote(OrderGetString(ORDER_SYMBOL))+
         ","+JsonQuote("order_type")+":"+IntegerToString((int)type)+
         ","+JsonQuote("volume_initial")+":"+DoubleToString(OrderGetDouble(ORDER_VOLUME_INITIAL),4)+
         ","+JsonQuote("volume_current")+":"+DoubleToString(OrderGetDouble(ORDER_VOLUME_CURRENT),4)+
         ","+JsonQuote("price_open")+":"+DoubleToString(OrderGetDouble(ORDER_PRICE_OPEN),10)+
         ","+JsonQuote("stop_loss")+":"+DoubleToString(OrderGetDouble(ORDER_SL),10)+
         ","+JsonQuote("take_profit")+":"+DoubleToString(OrderGetDouble(ORDER_TP),10)+
         ","+JsonQuote("time")+":"+IntegerToString((long)OrderGetInteger(ORDER_TIME_SETUP))+"}";
   }
   return out+"]";
}

string PositionsData()
{
   string out="["; bool first=true;
   for(int i=0;i<PositionsTotal();i++)
   {
      ulong ticket=PositionGetTicket(i); if(ticket==0) continue;
      ENUM_POSITION_TYPE type=(ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
      if(!first) out+=",";
      first=false;
      out+="{"+JsonQuote("position_id")+":"+JsonQuote(IntegerToString((long)ticket))+
         ","+JsonQuote("broker_position_id")+":"+JsonQuote(IntegerToString((long)PositionGetInteger(POSITION_IDENTIFIER)))+
         ","+JsonQuote("side")+":"+JsonQuote(type==POSITION_TYPE_BUY ? "BUY" : "SELL")+
         ","+JsonQuote("symbol")+":"+JsonQuote(PositionGetString(POSITION_SYMBOL))+
         ","+JsonQuote("volume")+":"+DoubleToString(PositionGetDouble(POSITION_VOLUME),4)+
         ","+JsonQuote("open_price")+":"+DoubleToString(PositionGetDouble(POSITION_PRICE_OPEN),10)+
         ","+JsonQuote("current_price")+":"+DoubleToString(PositionGetDouble(POSITION_PRICE_CURRENT),10)+
         ","+JsonQuote("stop_loss")+":"+DoubleToString(PositionGetDouble(POSITION_SL),10)+
         ","+JsonQuote("take_profit")+":"+DoubleToString(PositionGetDouble(POSITION_TP),10)+
         ","+JsonQuote("unrealized_pnl")+":"+DoubleToString(PositionGetDouble(POSITION_PROFIT),2)+
         ","+JsonQuote("overnight_swap")+":"+DoubleToString(PositionGetDouble(POSITION_SWAP),2)+
         ","+JsonQuote("time")+":"+IntegerToString((long)PositionGetInteger(POSITION_TIME))+"}";
   }
   return out+"]";
}

string DealsData()
{
   datetime from=TimeCurrent()-86400*3650;
   HistorySelect(from,TimeCurrent());
   string out="["; bool first=true;
   for(int i=0;i<HistoryDealsTotal();i++)
   {
      ulong ticket=HistoryDealGetTicket(i); if(ticket==0) continue;
      ENUM_DEAL_TYPE type=(ENUM_DEAL_TYPE)HistoryDealGetInteger(ticket,DEAL_TYPE);
      if(type!=DEAL_TYPE_BUY && type!=DEAL_TYPE_SELL) continue;
      if(!first) out+=",";
      first=false;
      out+="{"+JsonQuote("ticket")+":"+JsonQuote(IntegerToString((long)ticket))+
         ","+JsonQuote("deal_id")+":"+JsonQuote(IntegerToString((long)ticket))+
         ","+JsonQuote("order")+":"+JsonQuote(IntegerToString((long)HistoryDealGetInteger(ticket,DEAL_ORDER)))+
         ","+JsonQuote("type")+":"+JsonQuote("TRADE")+
         ","+JsonQuote("side")+":"+JsonQuote(type==DEAL_TYPE_BUY ? "BUY" : "SELL")+
         ","+JsonQuote("symbol")+":"+JsonQuote(HistoryDealGetString(ticket,DEAL_SYMBOL))+
         ","+JsonQuote("volume")+":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_VOLUME),4)+
         ","+JsonQuote("price")+":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_PRICE),10)+
         ","+JsonQuote("profit")+":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_PROFIT),2)+
         ","+JsonQuote("commission")+":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_COMMISSION),2)+
         ","+JsonQuote("swap")+":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_SWAP),2)+
         ","+JsonQuote("time")+":"+IntegerToString((long)HistoryDealGetInteger(ticket,DEAL_TIME))+"}";
   }
   return out+"]";
}

string HistoryData()
{
   datetime from=TimeCurrent()-86400*3650;
   HistorySelect(from,TimeCurrent());
   ulong exits[];
   int total=HistoryDealsTotal();
   for(int i=0;i<total;i++)
   {
      ulong ticket=HistoryDealGetTicket(i);
      if(ticket==0) continue;
      ENUM_DEAL_TYPE type=(ENUM_DEAL_TYPE)HistoryDealGetInteger(ticket,DEAL_TYPE);
      ENUM_DEAL_ENTRY entry=(ENUM_DEAL_ENTRY)HistoryDealGetInteger(ticket,DEAL_ENTRY);
      if((type==DEAL_TYPE_BUY || type==DEAL_TYPE_SELL) &&
         (entry==DEAL_ENTRY_OUT || entry==DEAL_ENTRY_OUT_BY || entry==DEAL_ENTRY_INOUT))
      {
         ulong position_id=(ulong)HistoryDealGetInteger(ticket,DEAL_POSITION_ID);
         bool seen=false;
         for(int j=0;j<ArraySize(exits);j++) if(exits[j]==position_id) { seen=true; break; }
         if(!seen) { int n=ArraySize(exits); ArrayResize(exits,n+1); exits[n]=position_id; }
      }
   }
   string out="["; bool first=true;
   for(int p=0;p<ArraySize(exits);p++)
   {
      ulong position_id=exits[p];
      if(!HistorySelectByPosition(position_id)) continue;
      datetime opened=0,closed=0;
      double open_price=0,close_price=0,volume=0,profit=0,commission=0,swap=0;
      ENUM_DEAL_TYPE direction=DEAL_TYPE_BUY;
      ulong first_ticket=0;
      for(int j=0;j<HistoryDealsTotal();j++)
      {
         ulong deal=HistoryDealGetTicket(j); if(deal==0) continue;
         ENUM_DEAL_TYPE type=(ENUM_DEAL_TYPE)HistoryDealGetInteger(deal,DEAL_TYPE);
         ENUM_DEAL_ENTRY entry=(ENUM_DEAL_ENTRY)HistoryDealGetInteger(deal,DEAL_ENTRY);
         datetime deal_time=(datetime)HistoryDealGetInteger(deal,DEAL_TIME);
         if(entry==DEAL_ENTRY_IN || entry==DEAL_ENTRY_INOUT)
         {
            if(opened==0 || deal_time<opened)
            {
               opened=deal_time;
               open_price=HistoryDealGetDouble(deal,DEAL_PRICE);
               direction=type;
               volume=HistoryDealGetDouble(deal,DEAL_VOLUME);
               first_ticket=deal;
            }
         }
         if(entry==DEAL_ENTRY_OUT || entry==DEAL_ENTRY_OUT_BY || entry==DEAL_ENTRY_INOUT)
         {
            if(deal_time>=closed)
            {
               closed=deal_time;
               close_price=HistoryDealGetDouble(deal,DEAL_PRICE);
            }
         }
         profit+=HistoryDealGetDouble(deal,DEAL_PROFIT);
         commission+=HistoryDealGetDouble(deal,DEAL_COMMISSION);
         swap+=HistoryDealGetDouble(deal,DEAL_SWAP);
      }
      if(opened==0 || closed==0 || first_ticket==0) continue;
      if(!first) out+=",";
      first=false;
      out+="{"+JsonQuote("ticket")+":"+JsonQuote(IntegerToString((long)position_id))+
         ","+JsonQuote("order_id")+":"+JsonQuote(IntegerToString((long)position_id))+
         ","+JsonQuote("symbol")+":"+JsonQuote(HistoryDealGetString(first_ticket,DEAL_SYMBOL))+
         ","+JsonQuote("order_type")+":"+IntegerToString(direction==DEAL_TYPE_BUY ? 0 : 1)+
         ","+JsonQuote("volume")+":"+DoubleToString(volume,4)+
         ","+JsonQuote("open_price")+":"+DoubleToString(open_price,10)+
         ","+JsonQuote("close_price")+":"+DoubleToString(close_price,10)+
         ","+JsonQuote("profit")+":"+DoubleToString(profit,2)+
         ","+JsonQuote("commission")+":"+DoubleToString(commission,2)+
         ","+JsonQuote("swap")+":"+DoubleToString(swap,2)+
         ","+JsonQuote("open_time")+":"+IntegerToString((long)opened)+
         ","+JsonQuote("close_time")+":"+IntegerToString((long)closed)+"}";
   }
   return out+"]";
}

string ExecuteOperation(const string operation)
{
   if(operation=="handshake" || operation=="heartbeat")
      return "{"+JsonQuote("session_id")+":"+JsonQuote(g_session_id)+
         ","+JsonQuote("account")+":"+JsonQuote(IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN)))+
         ","+JsonQuote("server")+":"+JsonQuote(AccountInfoString(ACCOUNT_SERVER))+
         ","+JsonQuote("environment")+":"+JsonQuote(Environment)+"}";
   if(operation=="terminal") return TerminalData();
   if(operation=="user") return UserData();
   if(operation=="broker") return BrokerData();
   if(operation=="server") return ServerData();
   if(operation=="account") return AccountData();
   if(operation=="financial") return FinancialData();
   if(operation=="symbols") return SymbolsData();
   if(operation=="prices") return PricesData();
   if(operation=="orders") return OrdersData();
   if(operation=="positions") return PositionsData();
   if(operation=="deals" || operation=="executions") return DealsData();
   if(operation=="history") return HistoryData();
   if(operation=="trades" || operation=="activity") return "[]";
   return "{}";
}

bool SendHeartbeat()
{
   string login=IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN));
   string payload="{"+JsonQuote("account")+":"+JsonQuote(login)+
      ","+JsonQuote("server")+":"+JsonQuote(AccountInfoString(ACCOUNT_SERVER))+
      ","+JsonQuote("environment")+":"+JsonQuote(DetectedEnvironment())+
      ","+JsonQuote("terminal")+":"+JsonQuote(AccountInfoString(ACCOUNT_COMPANY))+
      ","+JsonQuote("terminal_build")+":"+JsonQuote(IntegerToString((int)TerminalInfoInteger(TERMINAL_BUILD)))+
      ","+JsonQuote("terminal_path")+":"+JsonQuote(TerminalInfoString(TERMINAL_PATH))+"}";
   string message="{"+JsonQuote("protocol_version")+":"+JsonQuote("1.0")+
      ","+JsonQuote("bridge_version")+":"+JsonQuote("1.0")+","+JsonQuote("role")+":"+JsonQuote("terminal")+
      ","+JsonQuote("workspace_id")+":"+JsonQuote(WorkspaceId)+","+JsonQuote("connection_id")+":"+JsonQuote(ConnectionId)+
      ","+JsonQuote("request_id")+":"+JsonQuote(NewRequestId())+","+JsonQuote("operation")+":"+JsonQuote("heartbeat")+
      ","+JsonQuote("session_id")+":"+(g_session_id=="" ? "null" : JsonQuote(g_session_id))+
      ","+JsonQuote("payload")+":"+payload+"}";
   string response;
   if(!HttpPost(message,response)) return false;
   string session=JsonStringValue(ResponseData(response),"session_id");
   if(session!="") g_session_id=session;
   return g_session_id!="";
}

bool SendResponse(const string command_id,const string operation,const string data)
{
   string payload="{"+JsonQuote("request_id")+":"+JsonQuote(command_id)+
      ","+JsonQuote("operation")+":"+JsonQuote(operation)+","+JsonQuote("ok")+":true,"+
      JsonQuote("data")+":"+data+","+JsonQuote("error")+":null}";
   string message="{"+JsonQuote("protocol_version")+":"+JsonQuote("1.0")+
      ","+JsonQuote("bridge_version")+":"+JsonQuote("1.0")+","+JsonQuote("role")+":"+JsonQuote("terminal")+
      ","+JsonQuote("workspace_id")+":"+JsonQuote(WorkspaceId)+","+JsonQuote("connection_id")+":"+JsonQuote(ConnectionId)+
      ","+JsonQuote("request_id")+":"+JsonQuote(NewRequestId())+","+JsonQuote("operation")+":"+JsonQuote("response")+
      ","+JsonQuote("session_id")+":"+JsonQuote(g_session_id)+","+JsonQuote("payload")+":"+payload+"}";
   string response;
   return HttpPost(message,response);
}

void PollBridge()
{
   if(g_session_id=="") return;
   string message="{"+JsonQuote("protocol_version")+":"+JsonQuote("1.0")+
      ","+JsonQuote("bridge_version")+":"+JsonQuote("1.0")+","+JsonQuote("role")+":"+JsonQuote("terminal")+
      ","+JsonQuote("workspace_id")+":"+JsonQuote(WorkspaceId)+","+JsonQuote("connection_id")+":"+JsonQuote(ConnectionId)+
      ","+JsonQuote("request_id")+":"+JsonQuote(NewRequestId())+","+JsonQuote("operation")+":"+JsonQuote("poll")+
      ","+JsonQuote("session_id")+":"+JsonQuote(g_session_id)+","+JsonQuote("payload")+":{}}";
   string response;
   if(!HttpPost(message,response)) return;
   string data=ResponseData(response);
   if(data=="" || data=="null") return;
   string command_id=JsonStringValue(data,"request_id");
   string operation=JsonStringValue(data,"operation");
   if(command_id=="" || operation=="") return;
   SendResponse(command_id,operation,ExecuteOperation(operation));
}

int OnInit()
{
   if(BridgeURL=="" || StringLen(BridgeToken)<32 || WorkspaceId=="" || ConnectionId=="" ||
      (Environment!="development" && Environment!="production"))
   {
      Print("[TTL MT5 BRIDGE] Setup incomplete. Download the personalized EA from this Provider Connection.");
      return INIT_PARAMETERS_INCORRECT;
   }
   if(StringFind(BridgeURL,"https://")!=0)
   {
      Print("[TTL MT5 BRIDGE] The bridge endpoint must use HTTPS.");
      return INIT_PARAMETERS_INCORRECT;
   }
   MathSrand((int)GetTickCount());
   EventSetTimer(1);
   SendHeartbeat();
   g_last_heartbeat_ms=GetTickCount();
   g_last_poll_ms=g_last_heartbeat_ms;
   Print("[TTL MT5 BRIDGE] Started for ",(ConnectionName=="" ? ConnectionId : ConnectionName),
      " environment=",Environment);
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   Print("[TTL MT5 BRIDGE] Stopped. reason=",reason);
}

void OnTimer()
{
   uint now=GetTickCount();
   uint heartbeat_ms=(uint)MathMax(TTL_MIN_HEARTBEAT_SECONDS,HeartbeatSeconds)*1000;
   uint poll_ms=(uint)MathMax(TTL_MIN_POLL_SECONDS,PollSeconds)*1000;
   if((uint)(now-g_last_heartbeat_ms)>=heartbeat_ms)
   {
      g_last_heartbeat_ms=now;
      SendHeartbeat();
   }
   if((uint)(now-g_last_poll_ms)>=poll_ms)
   {
      PollBridge();
      g_last_poll_ms=GetTickCount();
   }
}
