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

string JsonEscape(const string value)
{
   string result=value;
   StringReplace(result,"\\","\\\\");
   StringReplace(result,"""","\""");
   StringReplace(result,"\r","\\r");
   StringReplace(result,"\n","\\n");
   return result;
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
   if(status<200 || status>=300 || StringFind(response,"""ok"":false")>=0)
   {
      Print("[TTL MT5 BRIDGE] Request rejected. HTTP=",status," body=",response);
      return false;
   }
   return true;
}

string JsonStringValue(const string json,const string key)
{
   string pattern=""""+key+""":""";
   int start=StringFind(json,pattern);
   if(start<0) return "";
   start+=StringLen(pattern);
   int end=StringFind(json,"""",start);
   if(end<0) return "";
   return StringSubstr(json,start,end-start);
}

string JsonObjectValue(const string json,const string key)
{
   string pattern=""""+key+""":{";
   int start=StringFind(json,pattern);
   if(start<0) return "";
   start+=StringLen(pattern)-1;
   int depth=0;
   bool quoted=false;
   for(int i=start;i<StringLen(json);i++)
   {
      string ch=StringSubstr(json,i,1);
      if(ch=="""" && (i==0 || StringSubstr(json,i-1,1)!="\\")) quoted=!quoted;
      if(quoted) continue;
      if(ch=="{") depth++;
      if(ch=="}")
      {
         depth--;
         if(depth==0) return StringSubstr(json,start,i-start+1);
      }
   }
   return "";
}

string ResponseData(const string response)
{
   string data=JsonObjectValue(response,"data");
   if(data=="")
   {
      int pos=StringFind(response,"""data"":");
      if(pos>=0)
      {
         pos+=7;
         while(pos<StringLen(response) && StringGetCharacter(response,pos)<=32) pos++;
         if(StringSubstr(response,pos,1)=="[")
         {
            int depth=0; bool quoted=false;
            for(int i=pos;i<StringLen(response);i++)
            {
               string ch=StringSubstr(response,i,1);
               if(ch=="""" && (i==0 || StringSubstr(response,i-1,1)!="\\")) quoted=!quoted;
               if(quoted) continue;
               if(ch=="[") depth++;
               if(ch=="]" && --depth==0) return StringSubstr(response,pos,i-pos+1);
            }
         }
         if(StringSubstr(response,pos,4)=="null") return "null";
      }
   }
   return data;
}

bool SendHeartbeat()
{
   string payload="{""account"":"""+IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN))+""",""server"":"""+
      JsonEscape(AccountInfoString(ACCOUNT_SERVER))+""",""environment"":"""+Environment+
      """,""terminal"":"""+JsonEscape(AccountInfoString(ACCOUNT_COMPANY))+""",""terminal_build"":""+
      IntegerToString((int)TerminalInfoInteger(TERMINAL_BUILD))+""",""terminal_path"":""+
      JsonEscape(TerminalInfoString(TERMINAL_PATH))+"""}";
   string message="{""protocol_version"":""1.0"",""bridge_version"":""1.0"",""role"":""terminal"",""workspace_id"":"""+
      WorkspaceId+""",""connection_id"":"""+JsonEscape(ConnectionId)+""",""request_id"":"""+NewRequestId()+
      """,""operation"":""heartbeat"",""session_id"":"+(g_session_id=="" ? "null" : """+g_session_id+""" )+
      ",""payload"":"+payload+"}";
   string response;
   if(!HttpPost(message,response)) return false;
   string session=JsonStringValue(ResponseData(response),"session_id");
   if(session!="") g_session_id=session;
   return g_session_id!="";
}

string TerminalData()
{
   return "{""terminal_name"":"""+JsonEscape(AccountInfoString(ACCOUNT_COMPANY))+""",""platform_build"":"+
      IntegerToString((int)TerminalInfoInteger(TERMINAL_BUILD))+",""executable_path"":"""+
      JsonEscape(TerminalInfoString(TERMINAL_PATH))+""",""operating_system"":""Windows"",""language"":"""+
      JsonEscape(TerminalInfoString(TERMINAL_LANGUAGE))+"""}";
}

string UserData()
{
   return "{""user_id"":"""+IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN))+""",""login"":"""+
      IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN))+""",""display_name"":"""+
      JsonEscape(AccountInfoString(ACCOUNT_NAME))+"""}";
}

string BrokerData()
{
   return "{""broker_name"":"""+JsonEscape(AccountInfoString(ACCOUNT_COMPANY))+"""}";
}

string ServerData()
{
   return "{""server_name"":"""+JsonEscape(AccountInfoString(ACCOUNT_SERVER))+"""}";
}

string AccountData()
{
   ENUM_ACCOUNT_TRADE_MODE mode=(ENUM_ACCOUNT_TRADE_MODE)AccountInfoInteger(ACCOUNT_TRADE_MODE);
   string state=(mode==ACCOUNT_TRADE_MODE_REAL ? "live" : "demo");
   return "{""broker_account_id"":"""+IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN))+""",""account_name"":"""+
      JsonEscape(AccountInfoString(ACCOUNT_NAME))+""",""account_type"":"""+IntegerToString((int)mode)+
      """,""account_state"":"""+state+""",""currency"":"""+JsonEscape(AccountInfoString(ACCOUNT_CURRENCY))+
      """,""leverage"":"+IntegerToString((long)AccountInfoInteger(ACCOUNT_LEVERAGE))+
      ",""trading_enabled"":"+((bool)AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) ? "true" : "false")+
      ",""margin_mode"":"+IntegerToString((int)AccountInfoInteger(ACCOUNT_MARGIN_MODE))+"}";
}

string FinancialData()
{
   return "{""balance"":"+DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE),2)+
      ",""equity"":"+DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY),2)+
      ",""margin"":"+DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN),2)+
      ",""buying_power"":"+DoubleToString(AccountInfoDouble(ACCOUNT_MARGIN_FREE),2)+"}";
}

string SymbolsData()
{
   string out="["; bool first=true;
   int total=SymbolsTotal(true);
   for(int i=0;i<total;i++)
   {
      string symbol=SymbolName(i,true);
      if(symbol=="") continue;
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
      out+="{""name"":"""+JsonEscape(symbol)+""",""digits"":"+IntegerToString(digits)+
         ",""point"":"+DoubleToString(point,10)+",""trade_contract_size"":"+DoubleToString(contract,4)+
         ",""trade_tick_size"":"+DoubleToString(tick_size,10)+",""trade_tick_value"":"+DoubleToString(tick_value,8)+
         ",""volume_min"":"+DoubleToString(volume_min,4)+",""volume_max"":"+DoubleToString(volume_max,4)+
         ",""volume_step"":"+DoubleToString(volume_step,4)+"}";
   }
   return out+"]";
}

string PricesData()
{
   string out="["; bool first=true;
   int total=SymbolsTotal(true);
   for(int i=0;i<total;i++)
   {
      string symbol=SymbolName(i,true); if(symbol=="") continue;
      MqlTick tick; if(!SymbolInfoTick(symbol,tick)) continue;
      if(!first) out+=",";
      first=false;
      out+="{""name"":"""+JsonEscape(symbol)+""",""time"":"+IntegerToString((long)tick.time)+
         ",""bid"":"+DoubleToString(tick.bid,10)+",""ask"":"+DoubleToString(tick.ask,10)+
         ",""last"":"+DoubleToString(tick.last,10)+"}";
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
      out+="{""order_id"":"""+IntegerToString((long)ticket)+""",""symbol"":"""+
         JsonEscape(OrderGetString(ORDER_SYMBOL))+""",""order_type"":"+IntegerToString((int)type)+
         ",""volume_initial"":"+DoubleToString(OrderGetDouble(ORDER_VOLUME_INITIAL),4)+
         ",""volume_current"":"+DoubleToString(OrderGetDouble(ORDER_VOLUME_CURRENT),4)+
         ",""price_open"":"+DoubleToString(OrderGetDouble(ORDER_PRICE_OPEN),10)+
         ",""stop_loss"":"+DoubleToString(OrderGetDouble(ORDER_SL),10)+
         ",""take_profit"":"+DoubleToString(OrderGetDouble(ORDER_TP),10)+
         ",""time"":"+IntegerToString((long)OrderGetInteger(ORDER_TIME_SETUP))+"}";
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
      out+="{""position_id"":"""+IntegerToString((long)ticket)+""",""broker_position_id"":"""+
         IntegerToString((long)PositionGetInteger(POSITION_IDENTIFIER))+""",""side"":"""+
         (type==POSITION_TYPE_BUY ? "BUY" : "SELL")+""",""symbol"":"""+JsonEscape(PositionGetString(POSITION_SYMBOL))+
         """,""volume"":"+DoubleToString(PositionGetDouble(POSITION_VOLUME),4)+
         ",""open_price"":"+DoubleToString(PositionGetDouble(POSITION_PRICE_OPEN),10)+
         ",""current_price"":"+DoubleToString(PositionGetDouble(POSITION_PRICE_CURRENT),10)+
         ",""stop_loss"":"+DoubleToString(PositionGetDouble(POSITION_SL),10)+
         ",""take_profit"":"+DoubleToString(PositionGetDouble(POSITION_TP),10)+
         ",""unrealized_pnl"":"+DoubleToString(PositionGetDouble(POSITION_PROFIT),2)+
         ",""overnight_swap"":"+DoubleToString(PositionGetDouble(POSITION_SWAP),2)+
         ",""time"":"+IntegerToString((long)PositionGetInteger(POSITION_TIME))+"}";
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
      out+="{""ticket"":"""+IntegerToString((long)ticket)+""",""deal_id"":"""+IntegerToString((long)ticket)+
         """,""order"":"""+IntegerToString((long)HistoryDealGetInteger(ticket,DEAL_ORDER))+""",""type"":""TRADE"",""side"":"""+
         (type==DEAL_TYPE_BUY ? "BUY" : "SELL")+""",""symbol"":"""+JsonEscape(HistoryDealGetString(ticket,DEAL_SYMBOL))+
         """,""volume"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_VOLUME),4)+
         ",""price"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_PRICE),10)+
         ",""profit"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_PROFIT),2)+
         ",""commission"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_COMMISSION),2)+
         ",""swap"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_SWAP),2)+
         ",""time"":"+IntegerToString((long)HistoryDealGetInteger(ticket,DEAL_TIME))+"}";
   }
   return out+"]";
}

string HistoryData()
{
   datetime from=TimeCurrent()-86400*3650;
   HistorySelect(from,TimeCurrent());
   string out="["; bool first=true;
   for(int i=0;i<HistoryDealsTotal();i++)
   {
      ulong ticket=HistoryDealGetTicket(i); if(ticket==0) continue;
      ENUM_DEAL_TYPE type=(ENUM_DEAL_TYPE)HistoryDealGetInteger(ticket,DEAL_TYPE);
      if(type!=DEAL_TYPE_BUY && type!=DEAL_TYPE_SELL) continue;
      ENUM_DEAL_ENTRY entry=(ENUM_DEAL_ENTRY)HistoryDealGetInteger(ticket,DEAL_ENTRY);
      if(entry!=DEAL_ENTRY_OUT && entry!=DEAL_ENTRY_OUT_BY && entry!=DEAL_ENTRY_INOUT) continue;
      if(!first) out+=",";
      first=false;
      out+="{""ticket"":"""+IntegerToString((long)ticket)+""",""order_id"":"""+
         IntegerToString((long)HistoryDealGetInteger(ticket,DEAL_ORDER))+""",""symbol"":"""+
         JsonEscape(HistoryDealGetString(ticket,DEAL_SYMBOL))+""",""order_type"":"+
         IntegerToString((type==DEAL_TYPE_BUY ? 0 : 1))+",""volume"":"+
         DoubleToString(HistoryDealGetDouble(ticket,DEAL_VOLUME),4)+
         ",""open_price"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_PRICE),10)+
         ",""close_price"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_PRICE),10)+
         ",""profit"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_PROFIT),2)+
         ",""commission"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_COMMISSION),2)+
         ",""swap"":"+DoubleToString(HistoryDealGetDouble(ticket,DEAL_SWAP),2)+
         ",""open_time"":"+IntegerToString((long)HistoryDealGetInteger(ticket,DEAL_TIME))+
         ",""close_time"":"+IntegerToString((long)HistoryDealGetInteger(ticket,DEAL_TIME))+"}";
   }
   return out+"]";
}

string ExecuteOperation(const string operation)
{
   if(operation=="handshake" || operation=="heartbeat")
      return "{""session_id"":"""+JsonEscape(g_session_id)+""",""account"":"""+
         IntegerToString((long)AccountInfoInteger(ACCOUNT_LOGIN))+""",""server"":"""+
         JsonEscape(AccountInfoString(ACCOUNT_SERVER))+""",""environment"":"""+Environment+"""}";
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

bool SendResponse(const string command_id,const string operation,const string data)
{
   string payload="{""request_id"":"""+JsonEscape(command_id)+""",""operation"":"""+
      JsonEscape(operation)+""",""ok"":true,""data"":"+data+",""error"":null}";
   string message="{""protocol_version"":""1.0"",""bridge_version"":""1.0"",""role"":""terminal"",""workspace_id"":"""+
      WorkspaceId+""",""connection_id"":"""+JsonEscape(ConnectionId)+""",""request_id"":"""+NewRequestId()+
      """,""operation"":""response"",""session_id"":"""+JsonEscape(g_session_id)+""",""payload"":"+payload+"}";
   string response;
   return HttpPost(message,response);
}

void PollBridge()
{
   if(g_session_id=="") return;
   string message="{""protocol_version"":""1.0"",""bridge_version"":""1.0"",""role"":""terminal"",""workspace_id"":"""+
      WorkspaceId+""",""connection_id"":"""+JsonEscape(ConnectionId)+""",""request_id"":"""+NewRequestId()+
      """,""operation"":""poll"",""session_id"":"""+JsonEscape(g_session_id)+""",""payload"":{}}";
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
