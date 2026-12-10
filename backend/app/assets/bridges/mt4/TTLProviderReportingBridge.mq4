#property strict
#property version   "1.3"
#property description "TTL read-only MT4 Provider Reporting bridge."

input int    PollIntervalSeconds = 1;
input string BridgeToken          = "";
input string RequestPrefix       = "ttl_provider_report_request_";
input string ResponsePrefix      = "ttl_provider_report_response_";
input string ErrorPrefix         = "ttl_provider_report_error_";

#define OP_BALANCE 6
#define OP_CREDIT  7

struct RequestData
{
   string version;
   string report_id;
   string account_id;
   string bridge_token;
   string request_token;
   string output_file;
   datetime period_start;
   datetime period_end;
};

struct Stats
{
   double deposits;
   double withdrawals;
   double closed_trade_pl;
   double floating_pl;
   double gross_profit;
   double gross_loss;
   double largest_profit;
   double largest_loss;
   double profit_sum;
   double loss_sum;
   int total_trades;
   int long_trades;
   int short_trades;
   int profit_trades;
   int loss_trades;
};

int OnInit()
{
   int poll_interval = PollIntervalSeconds;
   if(poll_interval < 1)
      poll_interval = 1;

   if(!EventSetTimer(poll_interval))
   {
      Print("TTLProviderReportingBridge: EventSetTimer failed, error=", GetLastError());
      return(INIT_FAILED);
   }

   Print("TTLProviderReportingBridge v1.2 started for account ", IntegerToString(AccountNumber()),
         " on server ", AccountServer());
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   Print("TTLProviderReportingBridge stopped.");
}

void OnTimer()
{
   ProcessRequests();
}

void ProcessRequests()
{
   // Every MT4 terminal sees FILE_COMMON. Each bridge only claims requests
   // addressed to its own authenticated account.
   string filename = "";
   long search = FileFindFirst(RequestPrefix + "*.req", filename, FILE_COMMON);
   if(search == INVALID_HANDLE)
      return;

   bool more = true;
   while(more)
   {
      ProcessRequestFile(filename);
      more = FileFindNext(search, filename);
   }

   FileFindClose(search);
}

void ProcessRequestFile(const string filename)
{
   RequestData req;
   if(!LoadRequest(filename, req))
   {
      FileDelete(filename, FILE_COMMON);
      return;
   }

   string response_path = req.output_file;
   if(response_path == "")
      response_path = ResponsePrefix + req.request_token + ".html";

   string error_path = ErrorPrefix + req.request_token + ".err";

   // FILE_COMMON is shared by every MT4 terminal instance. The bridge is
   // authorized by BOTH the requested account and the connection-scoped
   // pairing credential embedded in this personalized artifact.
   string current_account = IntegerToString(AccountNumber());
   if(req.account_id != "" && req.account_id != current_account)
      return;

   string expected_bridge_token = BridgeToken;
   string request_bridge_token = req.bridge_token;

   FileDelete(response_path, FILE_COMMON);
   FileDelete(error_path, FILE_COMMON);

   if(expected_bridge_token == "")
   {
      WriteError(error_path, "MT4 reporting bridge has no active pairing credential. Download the personalized bridge again from TTL.");
      FileDelete(filename, FILE_COMMON);
      return;
   }

   if(request_bridge_token == "" || request_bridge_token != expected_bridge_token)
   {
      WriteError(error_path, "MT4 reporting bridge pairing credential mismatch. Use the personalized reporting bridge for this Provider Connection.");
      FileDelete(filename, FILE_COMMON);
      return;
   }

   if(req.report_id == "")
   {
      WriteError(error_path, "REPORT_ID is required.");
      FileDelete(filename, FILE_COMMON);
      return;
   }

   if(!WriteReport(response_path, req))
   {
      WriteError(error_path, "Unable to generate the MT4 provider reporting artifact.");
   }

   FileDelete(filename, FILE_COMMON);
}

bool LoadRequest(const string filename, RequestData &req)
{
   int handle = FileOpen(
      filename,
      FILE_READ|FILE_TXT|FILE_ANSI|FILE_COMMON|FILE_SHARE_READ|FILE_SHARE_WRITE
   );

   if(handle == INVALID_HANDLE)
      return(false);

   req.version = "";
   req.report_id = "";
   req.account_id = "";
   req.bridge_token = "";
   req.request_token = "";
   req.output_file = "";
   req.period_start = 0;
   req.period_end = 0;

   while(!FileIsEnding(handle))
   {
      string line = FileReadString(handle);
      if(line == "")
         continue;

      int split = StringFind(line, "=");
      if(split <= 0)
         continue;

      string key = StringSubstr(line, 0, split);
      string value = StringSubstr(line, split + 1);

      if(key == "VERSION")           req.version = value;
      else if(key == "REPORT_ID")    req.report_id = value;
      else if(key == "ACCOUNT_ID")   req.account_id = value;
      else if(key == "BRIDGE_TOKEN")  req.bridge_token = value;
      else if(key == "REQUEST_TOKEN")req.request_token = value;
      else if(key == "OUTPUT_FILE")  req.output_file = value;
      else if(key == "PERIOD_START") req.period_start = ParseISODate(value);
      else if(key == "PERIOD_END")   req.period_end = ParseISODate(value);
   }

   FileClose(handle);
   return(true);
}

datetime ParseISODate(string value)
{
   if(value == "")
      return(0);

   StringReplace(value, "T", " ");
   int dot = StringFind(value, ".");
   if(dot > 0)
   {
      // Fractional seconds are ignored; MT4 history has second precision.
      value = StringSubstr(value, 0, dot);
   }

   int z = StringFind(value, "Z");
   if(z >= 0)
      value = StringSubstr(value, 0, z);

   return(StringToTime(value));
}

bool InRequestedPeriod(datetime event_time, const RequestData &req)
{
   if(event_time == 0)
      return(true);

   if(req.period_start != 0 && event_time < req.period_start)
      return(false);

   if(req.period_end != 0 && event_time > req.period_end)
      return(false);

   return(true);
}

bool WriteReport(const string filename, const RequestData &req)
{
   int file = FileOpen(
      filename,
      FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_COMMON|FILE_SHARE_READ
   );

   if(file == INVALID_HANDLE)
   {
      Print("TTLProviderReportingBridge: FileOpen failed for ", filename,
            " error=", GetLastError());
      return(false);
   }

   Stats stats;
   ZeroMemory(stats);

   WriteLine(file, "<!DOCTYPE HTML PUBLIC \"-//W3C//DTD HTML 4.01//EN\" \"http://www.w3.org/TR/html4/strict.dtd\">");
   WriteLine(file, "<html><head><title>Statement: " + Html(AccountNumber()) + "</title>");
   WriteLine(file, "<style>td { font: 8pt Tahoma,Arial; } .mspt { mso-number-format:\\#\\,\\#\\#0\\.00; }</style>");
   WriteLine(file, "</head><body topmargin=1 marginheight=1><div align=center>");
   WriteLine(file, "<div style=\"font:20pt Times New Roman\"><b>MetaQuotes Software Corp.</b></div><br>");

   WriteLine(file, "<table cellspacing=1 cellpadding=3 border=0>");
   WriteLine(file, "<tr align=left>");
   WriteLine(file, "<td colspan=2><b>Account: " + Html(AccountNumber()) + "</b></td>");
   WriteLine(file, "<td colspan=5><b>Name: " + Html(AccountName()) + "</b></td>");
   WriteLine(file, "<td colspan=2><b>Currency: " + Html(AccountCurrency()) + "</b></td>");
   WriteLine(file, "<td colspan=2><b>Leverage: " + Html(AccountLeverage()) + "</b></td>");
   WriteLine(file, "<td colspan=3 align=right><b>" + Html(ReportDate(TimeCurrent())) + "</b></td></tr>");

   WriteLine(file, "<tr align=left><td colspan=14><b>Closed Transactions:</b></td></tr>");
   WriteLine(file, "<tr align=center bgcolor=\"#C0C0C0\">");
   WriteLine(file, "<td>Ticket</td><td nowrap>Open Time</td><td>Type</td><td>Size</td><td>Item</td>");
   WriteLine(file, "<td>Price</td><td>S / L</td><td>T / P</td><td nowrap>Close Time</td>");
   WriteLine(file, "<td>Price</td><td>Commission</td><td>Taxes</td><td>Swap</td><td>Profit</td></tr>");

   WriteClosedHistory(file, req, stats);

   WriteLine(file, "<tr align=right><td colspan=12 align=right><b>Closed P/L:</b></td>");
   WriteLine(file, "<td colspan=2 align=right title=\"Commission + Swap + Profit + Taxes\" class=mspt><b>" +
      Num(stats.closed_trade_pl) + "</b></td></tr>");

   WriteLine(file, "<tr align=left><td colspan=14><b>Open Trades:</b></td></tr>");
   WriteLine(file, "<tr align=center bgcolor=\"#C0C0C0\">");
   WriteLine(file, "<td>Ticket</td><td nowrap>Open Time</td><td>Type</td><td>Size</td><td>Item</td>");
   WriteLine(file, "<td>Price</td><td>S / L</td><td>T / P</td><td>&nbsp;</td><td>Price</td>");
   WriteLine(file, "<td>Commission</td><td>Taxes</td><td>Swap</td><td>Profit</td></tr>");

   WriteOpenTrades(file, stats);

   WriteLine(file, "<tr><td colspan=14 style=\"font:1pt arial\">&nbsp;</td></tr>");
   WriteLine(file, "<tr align=left><td colspan=14><b>Working Orders:</b></td></tr>");
   WriteLine(file, "<tr align=center bgcolor=\"#C0C0C0\">");
   WriteLine(file, "<td>Ticket</td><td nowrap>Open Time</td><td>Type</td><td>Size</td><td>Item</td>");
   WriteLine(file, "<td>Price</td><td>S / L</td><td>T / P</td><td colspan=2 nowrap>Market Price</td><td colspan=4>&nbsp;</td></tr>");

   WriteWorkingOrders(file);

   double floating = AccountProfit();
   stats.floating_pl = floating;

   WriteLine(file, "<tr><td colspan=10>&nbsp;</td><td colspan=2 align=right><b>Floating P/L:</b></td>");
   WriteLine(file, "<td colspan=2 align=right title=\"Commission + Swap + Profit\" class=mspt><b>" +
      Num(floating) + "</b></td></tr>");

   double net_funding = stats.deposits - stats.withdrawals;
   double balance = AccountBalance();
   double equity = AccountEquity();
   double margin = AccountMargin();
   double free_margin = AccountFreeMargin();
   double credit = AccountCredit();

   WriteLine(file, "<tr><td colspan=14 style=\"font:1pt arial\">&nbsp;</td></tr>");
   WriteLine(file, "<tr align=left><td colspan=14><b>Summary:</b></td></tr>");
   WriteLine(file, "<tr align=right>");
   WriteLine(file, "<td colspan=2><b>Deposit/Withdrawal:</b></td><td colspan=2 class=mspt><b>" +
      Num(net_funding) + "</b></td>");
   WriteLine(file, "<td colspan=4><b>Credit Facility:</b></td><td class=mspt><b>" +
      Num(credit) + "</b></td><td colspan=5>&nbsp;</td></tr>");

   WriteLine(file, "<tr align=right>");
   WriteLine(file, "<td colspan=2><b>Closed Trade P/L:</b></td><td colspan=2 class=mspt><b>" +
      Num(stats.closed_trade_pl) + "</b></td>");
   WriteLine(file, "<td colspan=4><b>Floating P/L:</b></td><td class=mspt><b>" +
      Num(floating) + "</b></td>");
   WriteLine(file, "<td colspan=3><b>Margin:</b></td><td colspan=2 class=mspt><b>" +
      Num(margin) + "</b></td></tr>");

   WriteLine(file, "<tr align=right>");
   WriteLine(file, "<td colspan=2><b>Balance:</b></td><td colspan=2 class=mspt><b>" +
      Num(balance) + "</b></td>");
   WriteLine(file, "<td colspan=4><b>Equity:</b></td><td class=mspt><b>" +
      Num(equity) + "</b></td>");
   WriteLine(file, "<td colspan=3><b>Free Margin:</b></td><td colspan=2 class=mspt><b>" +
      Num(free_margin) + "</b></td></tr>");

   WriteLine(file, "<tr><td colspan=14 style=\"font:1pt arial\">&nbsp;</td></tr>");
   WriteLine(file, "<tr align=left><td colspan=14><b>Details:</b></td></tr>");

   WriteStatistics(file, stats);

   WriteLine(file, "<tr><td colspan=14 style=\"font:1pt arial\">&nbsp;</td></tr>");
   WriteLine(file, "<tr align=left><td colspan=14><b>Bridge Metadata:</b></td></tr>");
   WriteLine(file, "<tr><td colspan=14><b>Server:</b> " + Html(AccountServer()) +
      " &nbsp; <b>Account:</b> " + Html(AccountNumber()) +
      " &nbsp; <b>ReadOnly:</b> true</td></tr>");
   WriteLine(file, "</table></div></body></html>");

   FileClose(file);
   return(true);
}

void WriteClosedHistory(const int file, const RequestData &req, Stats &stats)
{
   int total = OrdersHistoryTotal();

   for(int i = 0; i < total; i++)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_HISTORY))
         continue;

      datetime open_time = OrderOpenTime();
      datetime close_time = OrderCloseTime();
      int type = OrderType();

      if(!InRequestedPeriod(close_time > 0 ? close_time : open_time, req))
         continue;

      if(type == OP_BALANCE || type == OP_CREDIT)
      {
         double amount = OrderProfit();
         if(type == OP_BALANCE)
         {
            if(amount > 0) stats.deposits += amount;
            if(amount < 0) stats.withdrawals += MathAbs(amount);
         }

         WriteLine(file,
            "<tr align=right><td title=\"" + (type == OP_BALANCE ? "Deposit/Withdrawal" : "Credit") + "\">" +
            Html(OrderTicket()) + "</td><td class=msdate nowrap>" + Html(TimeToString(open_time, TIME_DATE|TIME_SECONDS)) +
            "</td><td>" + (type == OP_BALANCE ? "balance" : "credit") +
            "</td><td colspan=10 align=left>" + Html(OrderComment()) +
            "</td><td class=mspt>" + Num(amount) + "</td></tr>");
         continue;
      }

      if(type != OP_BUY && type != OP_SELL)
         continue;

      double profit = OrderProfit();
      double commission = OrderCommission();
      double swap = OrderSwap();
      double taxes = EMPTY_VALUE;
      double net = profit + commission + swap;

      stats.closed_trade_pl += net;
      if(profit > 0) {
         stats.gross_profit += profit;
         stats.largest_profit = MathMax(stats.largest_profit, profit);
         stats.profit_sum += profit;
         stats.profit_trades++;
      }
      if(profit < 0) {
         stats.gross_loss += profit;
         if(stats.largest_loss == 0 || profit < stats.largest_loss)
            stats.largest_loss = profit;
         stats.loss_sum += profit;
         stats.loss_trades++;
      }

      stats.total_trades++;
      if(type == OP_BUY) stats.long_trades++;
      if(type == OP_SELL) stats.short_trades++;

      WriteTradeRow(
         file,
         OrderTicket(),
         open_time,
         TypeName(type),
         OrderLots(),
         OrderSymbol(),
         OrderOpenPrice(),
         OrderStopLoss(),
         OrderTakeProfit(),
         close_time,
         OrderClosePrice(),
         commission,
         taxes,
         swap,
         profit
      );
   }
}

void WriteOpenTrades(const int file, Stats &stats)
{
   int total = OrdersTotal();
   for(int i = 0; i < total; i++)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;

      int type = OrderType();
      if(type != OP_BUY && type != OP_SELL)
         continue;

      WriteTradeRow(
         file,
         OrderTicket(),
         OrderOpenTime(),
         TypeName(type),
         OrderLots(),
         OrderSymbol(),
         OrderOpenPrice(),
         OrderStopLoss(),
         OrderTakeProfit(),
         0,
         (type == OP_BUY ? MarketInfo(OrderSymbol(), MODE_BID) : MarketInfo(OrderSymbol(), MODE_ASK)),
         OrderCommission(),
         EMPTY_VALUE,
         OrderSwap(),
         OrderProfit()
      );
   }
}

void WriteWorkingOrders(const int file)
{
   int total = OrdersTotal();
   for(int i = 0; i < total; i++)
   {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;

      int type = OrderType();
      if(type < OP_BUYLIMIT || type > OP_SELLSTOP)
         continue;

      double market_price = 0;
      if(type == OP_BUYLIMIT || type == OP_SELLLIMIT)
         market_price = type == OP_BUYLIMIT ? MarketInfo(OrderSymbol(), MODE_ASK) : MarketInfo(OrderSymbol(), MODE_BID);
      else
         market_price = type == OP_BUYSTOP ? MarketInfo(OrderSymbol(), MODE_ASK) : MarketInfo(OrderSymbol(), MODE_BID);

      WriteLine(file,
         "<tr align=right><td>" + Html(OrderTicket()) + "</td><td class=msdate nowrap>" +
         Html(TimeToString(OrderOpenTime(), TIME_DATE|TIME_SECONDS)) + "</td><td>" +
         Html(TypeName(type)) + "</td><td>" + Num(OrderLots()) + "</td><td>" +
         Html(OrderSymbol()) + "</td><td>" + Num(OrderOpenPrice()) + "</td><td>" +
         Num(OrderStopLoss()) + "</td><td>" + Num(OrderTakeProfit()) + "</td><td colspan=2>" +
         Num(market_price) + "</td><td colspan=4>&nbsp;</td></tr>");
   }
}

void WriteTradeRow(
   const int file,
   const int ticket,
   const datetime open_time,
   const string type_name,
   const double lots,
   const string symbol,
   const double open_price,
   const double sl,
   const double tp,
   const datetime close_time,
   const double close_price,
   const double commission,
   const double taxes,
   const double swap,
   const double profit
)
{
   string close_text = close_time == 0 ? "" : TimeToString(close_time, TIME_DATE|TIME_SECONDS);
   string close_price_text = close_time == 0 ? "" : Num(close_price);
   string commission_text = commission == EMPTY_VALUE ? "" : Num(commission);
   string taxes_text = taxes == EMPTY_VALUE ? "" : Num(taxes);

   WriteLine(file,
      "<tr align=right><td>" + Html(ticket) + "</td><td class=msdate nowrap>" +
      Html(TimeToString(open_time, TIME_DATE|TIME_SECONDS)) + "</td><td>" +
      Html(type_name) + "</td><td>" + Num(lots) + "</td><td>" + Html(symbol) + "</td><td>" +
      Num(open_price) + "</td><td>" + Num(sl) + "</td><td>" + Num(tp) + "</td><td class=msdate nowrap>" +
      Html(close_text) + "</td><td>" + close_price_text + "</td><td class=mspt>" +
      commission_text + "</td><td class=mspt>" + taxes_text + "</td><td class=mspt>" +
      Num(swap) + "</td><td class=mspt>" + Num(profit) + "</td></tr>");
}

void WriteStatistics(const int file, const Stats &stats)
{
   double net = stats.gross_profit + stats.gross_loss;
   double profit_factor = (stats.gross_loss < 0 ? stats.gross_profit / MathAbs(stats.gross_loss) : 0);
   double expected_payoff = stats.total_trades > 0 ? net / stats.total_trades : 0;
   double avg_profit = stats.profit_trades > 0 ? stats.profit_sum / stats.profit_trades : 0;
   double avg_loss = stats.loss_trades > 0 ? stats.loss_sum / stats.loss_trades : 0;
   double largest_loss = stats.largest_loss;

   WriteLine(file, "<tr align=right><td colspan=2><b>Gross Profit:</b></td><td colspan=2 class=mspt><b>" +
      Num(stats.gross_profit) + "</b></td><td colspan=4><b>Gross Loss:</b></td><td class=mspt><b>" +
      Num(stats.gross_loss) + "</b></td><td colspan=3><b>Total Net Profit:</b></td><td colspan=2 class=mspt><b>" +
      Num(net) + "</b></td></tr>");

   WriteLine(file, "<tr align=right><td colspan=2><b>Profit Factor:</b></td><td colspan=2 class=mspt><b>" +
      Num(profit_factor) + "</b></td><td colspan=4><b>Expected Payoff:</b></td><td class=mspt><b>" +
      Num(expected_payoff) + "</b></td><td colspan=5>&nbsp;</td></tr>");

   // MT4 exposes the complete order history but not a native OrderTaxes() API.
   // Do not fabricate tax/drawdown/consecutive-series values; leave unsupported
   // provider-report statistics blank in the bridge artifact.
   WriteLine(file, "<tr align=right><td colspan=2><b>Absolute Drawdown:</b></td><td colspan=2 class=mspt><b></b></td>");
   WriteLine(file, "<td colspan=4><b>Maximal Drawdown:</b></td><td class=mspt><b></b></td>");
   WriteLine(file, "<td colspan=3><b>Relative Drawdown:</b></td><td colspan=2 class=mspt><b></b></td></tr>");

   WriteLine(file, "<tr align=right><td colspan=2><b>Total Trades:</b></td><td colspan=2 class=mspt><b>" +
      IntegerToString(stats.total_trades) + "</b></td><td colspan=4><b>Short Positions (won %):</b></td><td class=mspt><b>" +
      IntegerToString(stats.short_trades) + "</b></td><td colspan=3><b>Long Positions (won %):</b></td><td colspan=2 class=mspt><b>" +
      IntegerToString(stats.long_trades) + "</b></td></tr>");

   double profit_pct = stats.total_trades > 0 ? (100.0 * stats.profit_trades / stats.total_trades) : 0;
   double loss_pct = stats.total_trades > 0 ? (100.0 * stats.loss_trades / stats.total_trades) : 0;

   WriteLine(file, "<tr align=right><td colspan=8><b>Profit Trades (% of total):</b></td><td class=mspt><b>" +
      IntegerToString(stats.profit_trades) + " (" + Num(profit_pct) + "%)</b></td><td colspan=3><b>Loss trades (% of total):</b></td><td colspan=2 class=mspt><b>" +
      IntegerToString(stats.loss_trades) + " (" + Num(loss_pct) + "%)</b></td></tr>");

   WriteLine(file, "<tr align=right><td colspan=2><b>Largest</b></td><td colspan=6><b>profit trade:</b></td><td class=mspt><b>" +
      Num(stats.largest_profit) + "</b></td><td colspan=3><b>loss trade:</b></td><td colspan=2 class=mspt><b>" +
      Num(largest_loss) + "</b></td></tr>");

   WriteLine(file, "<tr align=right><td colspan=2><b>Average</b></td><td colspan=6><b>profit trade:</b></td><td class=mspt><b>" +
      Num(avg_profit) + "</b></td><td colspan=3><b>loss trade:</b></td><td colspan=2 class=mspt><b>" +
      Num(avg_loss) + "</b></td></tr>");

   WriteLine(file, "<tr align=right><td colspan=14><b>Provider fields not exposed by the MT4 terminal API are intentionally left uncaptured.</b></td></tr>");
}

string TypeName(const int type)
{
   if(type == OP_BUY) return("buy");
   if(type == OP_SELL) return("sell");
   if(type == OP_BUYLIMIT) return("buy limit");
   if(type == OP_SELLLIMIT) return("sell limit");
   if(type == OP_BUYSTOP) return("buy stop");
   if(type == OP_SELLSTOP) return("sell stop");
   if(type == OP_BALANCE) return("balance");
   if(type == OP_CREDIT) return("credit");
   return("unknown");
}

string ReportDate(const datetime value)
{
   MqlDateTime dt;
   TimeToStruct(value, dt);
   string month = MonthName(dt.mon);
   return IntegerToString(dt.year) + " " + month + " " +
      StringFormat("%02d", dt.day) + ", " +
      StringFormat("%02d:%02d", dt.hour, dt.min);
}

string MonthName(const int month)
{
   switch(month)
   {
      case 1: return("January");
      case 2: return("February");
      case 3: return("March");
      case 4: return("April");
      case 5: return("May");
      case 6: return("June");
      case 7: return("July");
      case 8: return("August");
      case 9: return("September");
      case 10: return("October");
      case 11: return("November");
      case 12: return("December");
   }
   return("");
}

string Num(const double value)
{
   if(value == EMPTY_VALUE)
      return("");
   return DoubleToString(value, 2);
}

string Html(const string value)
{
   string out = value;
   StringReplace(out, "&", "&amp;");
   StringReplace(out, "<", "&lt;");
   StringReplace(out, ">", "&gt;");
   StringReplace(out, "\"", "&quot;");
   StringReplace(out, "'", "&#39;");
   return(out);
}

string Html(const int value)
{
   return(Html(IntegerToString(value)));
}

void WriteLine(const int file, const string line)
{
   FileWriteString(file, line + "\r\n");
}

void WriteError(const string filename, const string message)
{
   int file = FileOpen(filename, FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_COMMON);
   if(file == INVALID_HANDLE)
   {
      Print("TTLProviderReportingBridge: unable to write error file ", filename,
            " error=", GetLastError());
      return;
   }
   FileWriteString(file, message + "\r\n");
   FileClose(file);
}
