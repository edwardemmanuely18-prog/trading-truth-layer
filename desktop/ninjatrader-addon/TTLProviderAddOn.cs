// Copyright (c) Trading Truth Layer. All rights reserved.
// NinjaTrader 8 AddOn source. Import through NinjaTrader's NinjaScript Editor.
//
// This is a read-only, loopback-only bridge. It contains no order-entry,
// cancellation, account-connection, transfer, or withdrawal operations.

#region Using declarations
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Threading;
using NinjaTrader.Cbi;
using NinjaTrader.NinjaScript;
#endregion

namespace NinjaTrader.NinjaScript.AddOns
{
    public class TTLProviderAddOn : AddOnBase
    {
        private const int BridgePort = 17843;
        private const string BridgeVersion = "0.1.0";
        private const int MaxHeaderBytes = 16384;
        private const int MaxHeaderLines = 32;
        private const int MaxResponseBytes = 262144;
        private const int MaxAccounts = 32;
        private const int MaxRecordsPerAccount = 10;
        private const int MaxRecordsPerEndpoint = 320;
        private const string KeyFileName = "ninjatrader-bridge-key.dpapi.json";
        private static readonly byte[] KeyEntropy = Encoding.UTF8.GetBytes(
            "TradingTruthLayer.NinjaTrader.LocalBridge.ApiKey.v1");

        private TcpListener listener;
        private Thread listenerThread;
        private volatile bool stopping;
        private DateTime startedUtc;

        protected override void OnStateChange()
        {
            if (State == State.SetDefaults)
            {
                Name = "TTL Provider Connector";
                Description = "Read-only local TTL connector bridge for NinjaTrader.";
            }
            else if (State == State.Active)
            {
                try
                {
                    stopping = false;
                    startedUtc = DateTime.UtcNow;
                    listener = new TcpListener(IPAddress.Loopback, BridgePort);
                    listener.Start(8);
                    listenerThread = new Thread(ListenLoop);
                    listenerThread.IsBackground = true;
                    listenerThread.Name = "TTL-NinjaTrader-Loopback";
                    listenerThread.Start();
                }
                catch
                {
                    stopping = true;
                    if (listener != null)
                    {
                        try { listener.Stop(); } catch { }
                        listener = null;
                    }
                    // Fail closed: do not advertise a partially started bridge.
                }
            }
            else if (State == State.Terminated)
            {
                stopping = true;
                if (listener != null)
                {
                    try { listener.Stop(); } catch { }
                    listener = null;
                }
                if (listenerThread != null && listenerThread.IsAlive)
                    listenerThread.Join(2500);
                listenerThread = null;
            }
        }

        private void ListenLoop()
        {
            while (!stopping)
            {
                TcpClient client = null;
                try
                {
                    client = listener.AcceptTcpClient();
                    client.ReceiveTimeout = 2000;
                    client.SendTimeout = 2000;
                    using (client)
                        HandleClient(client);
                }
                catch (SocketException)
                {
                    if (!stopping)
                        Thread.Sleep(100);
                }
                catch (ObjectDisposedException)
                {
                    break;
                }
                catch
                {
                    if (client != null)
                    {
                        try { client.Close(); } catch { }
                    }
                }
            }
        }

        private static string ReadBoundedLine(StreamReader reader, int maximum)
        {
            StringBuilder value = new StringBuilder();
            while (value.Length <= maximum)
            {
                int next = reader.Read();
                if (next < 0)
                    return value.Length == 0 ? null : value.ToString();
                if (next == '\n')
                {
                    if (value.Length > 0 && value[value.Length - 1] == '\r')
                        value.Length--;
                    return value.ToString();
                }
                value.Append((char)next);
            }
            throw new InvalidDataException("header_line_too_large");
        }

        private void HandleClient(TcpClient client)
        {
            NetworkStream stream = client.GetStream();
            using (StreamReader reader = new StreamReader(
                stream, Encoding.ASCII, false, 1024, true))
            {
                string requestLine = ReadBoundedLine(reader, 2048);
                if (String.IsNullOrEmpty(requestLine))
                    return;

                string[] requestParts = requestLine.Split(new[] { ' ' },
                    StringSplitOptions.RemoveEmptyEntries);
                if (requestParts.Length != 3 ||
                    requestParts[2] != "HTTP/1.1" && requestParts[2] != "HTTP/1.0")
                {
                    WriteResponse(stream, 400, Error("http_request_invalid"));
                    return;
                }

                string method = requestParts[0];
                string target = requestParts[1];
                if (!target.StartsWith("/", StringComparison.Ordinal) ||
                    target.StartsWith("//", StringComparison.Ordinal) ||
                    target.IndexOf('#') >= 0 ||
                    target.IndexOf('\0') >= 0)
                {
                    WriteResponse(stream, 400, Error("http_target_invalid"));
                    return;
                }

                Dictionary<string, string> headers =
                    new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                int headerBytes = 0;
                for (int index = 0; index < MaxHeaderLines; index++)
                {
                    string line = ReadBoundedLine(reader, 4096);
                    if (line == null)
                    {
                        WriteResponse(stream, 400, Error("http_headers_incomplete"));
                        return;
                    }
                    headerBytes += line.Length + 2;
                    if (headerBytes > MaxHeaderBytes)
                    {
                        WriteResponse(stream, 431, Error("http_headers_too_large"));
                        return;
                    }
                    if (line.Length == 0)
                        break;
                    int separator = line.IndexOf(':');
                    if (separator <= 0)
                    {
                        WriteResponse(stream, 400, Error("http_header_invalid"));
                        return;
                    }
                    string name = line.Substring(0, separator).Trim();
                    string value = line.Substring(separator + 1).Trim();
                    if (headers.ContainsKey(name))
                    {
                        WriteResponse(stream, 400, Error("http_header_duplicate"));
                        return;
                    }
                    headers[name] = value;
                    if (index == MaxHeaderLines - 1)
                    {
                        WriteResponse(stream, 431, Error("http_header_count_exceeded"));
                        return;
                    }
                }

                string contentLength;
                if (headers.TryGetValue("Content-Length", out contentLength) &&
                    contentLength != "0")
                {
                    WriteResponse(stream, 400, Error("http_request_body_not_supported"));
                    return;
                }
                if (headers.ContainsKey("Transfer-Encoding"))
                {
                    WriteResponse(stream, 400, Error("http_transfer_encoding_not_supported"));
                    return;
                }
                if (!String.Equals(method, "GET", StringComparison.Ordinal))
                {
                    WriteResponse(stream, 405, Error("http_method_not_allowed"));
                    return;
                }

                string bearer;
                headers.TryGetValue("Authorization", out bearer);
                if (!AuthenticateBearer(bearer))
                {
                    WriteResponse(stream, 401, Error("bridge_authentication_required"));
                    return;
                }

                try
                {
                    string path = target.Split('?')[0];
                    Dictionary<string, string> query = ParseQuery(target);
                    int status;
                    object payload = Route(path, query, out status);
                    WriteResponse(stream, status, payload);
                }
                catch (InvalidDataException)
                {
                    WriteResponse(stream, 400, Error("http_query_invalid"));
                }
                catch (UriFormatException)
                {
                    WriteResponse(stream, 400, Error("http_query_invalid"));
                }
                catch
                {
                    // Do not serialize exception strings, local paths, or secrets.
                    WriteResponse(stream, 500, Error("bridge_internal_error"));
                }
            }
        }

        private static Dictionary<string, string> ParseQuery(string target)
        {
            Dictionary<string, string> result =
                new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            int index = target.IndexOf('?');
            if (index < 0 || index == target.Length - 1)
                return result;
            string raw = target.Substring(index + 1);
            foreach (string pair in raw.Split('&'))
            {
                string[] parts = pair.Split(new[] { '=' }, 2);
                string key = Uri.UnescapeDataString(parts[0].Replace("+", " "));
                string value = parts.Length == 2
                    ? Uri.UnescapeDataString(parts[1].Replace("+", " ")) : "";
                if (key.Length > 64 || value.Length > 256 ||
                    result.ContainsKey(key))
                    throw new InvalidDataException("query_invalid");
                result[key] = value;
            }
            return result;
        }

        private static bool AuthenticateBearer(string authorization)
        {
            const string prefix = "Bearer ";
            if (String.IsNullOrEmpty(authorization) ||
                !authorization.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                return false;

            string supplied = authorization.Substring(prefix.Length).Trim();
            if (supplied.Length < 32 || supplied.Length > 256)
                return false;

            string expected;
            try
            {
                expected = LoadLocalBearerKey();
            }
            catch
            {
                return false;
            }
            return FixedTimeEquals(supplied, expected);
        }

        private static bool FixedTimeEquals(string left, string right)
        {
            if (left == null || right == null)
                return false;
            byte[] a = Encoding.UTF8.GetBytes(left);
            byte[] b = Encoding.UTF8.GetBytes(right);
            int difference = a.Length ^ b.Length;
            int maximum = Math.Max(a.Length, b.Length);
            for (int index = 0; index < maximum; index++)
            {
                byte av = index < a.Length ? a[index] : (byte)0;
                byte bv = index < b.Length ? b[index] : (byte)0;
                difference |= av ^ bv;
            }
            return difference == 0;
        }

        private static void RejectReparseDirectory(string path)
        {
            DirectoryInfo directory = new DirectoryInfo(path);
            if (!directory.Exists)
                return;
            if ((directory.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("bridge_key_directory_unsafe");
        }

        private static string LoadLocalBearerKey()
        {
            string localAppData = Environment.GetFolderPath(
                Environment.SpecialFolder.LocalApplicationData);
            if (String.IsNullOrWhiteSpace(localAppData))
                throw new InvalidOperationException("local_app_data_unavailable");
            string rootDirectory = Path.Combine(localAppData, "Trading Truth Layer");
            string agentDirectory = Path.Combine(rootDirectory, "Windows Agent");
            RejectReparseDirectory(rootDirectory);
            RejectReparseDirectory(agentDirectory);
            string path = Path.Combine(agentDirectory, KeyFileName);
            FileInfo info = new FileInfo(path);
            if (!info.Exists || info.Length <= 0 || info.Length > 8192)
                throw new FileNotFoundException("bridge_key_not_provisioned");
            if ((info.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("bridge_key_file_unsafe");

            string json = File.ReadAllText(path, Encoding.UTF8);
            JavaScriptSerializer serializer = new JavaScriptSerializer();
            serializer.MaxJsonLength = 8192;
            object parsed = serializer.DeserializeObject(json);
            Dictionary<string, object> envelope =
                parsed as Dictionary<string, object>;
            if (envelope == null || envelope.Count != 3 ||
                !envelope.ContainsKey("version") ||
                !envelope.ContainsKey("provider") ||
                !envelope.ContainsKey("protected_api_key") ||
                Convert.ToInt32(envelope["version"], CultureInfo.InvariantCulture) != 1 ||
                !String.Equals(Convert.ToString(envelope["provider"]),
                    "ninjatrader", StringComparison.Ordinal) ||
                !(envelope["protected_api_key"] is string))
                throw new InvalidDataException("bridge_key_envelope_invalid");

            byte[] protectedValue = Convert.FromBase64String(
                (string)envelope["protected_api_key"]);
            byte[] plaintext = ProtectedData.Unprotect(
                protectedValue, KeyEntropy, DataProtectionScope.CurrentUser);
            string token = Encoding.ASCII.GetString(plaintext);
            if (token.Length != 43)
                throw new InvalidDataException("bridge_key_invalid");
            for (int i = 0; i < token.Length; i++)
            {
                char c = token[i];
                bool allowed = (c >= 'A' && c <= 'Z') ||
                    (c >= 'a' && c <= 'z') ||
                    (c >= '0' && c <= '9') || c == '_' || c == '-';
                if (!allowed)
                    throw new InvalidDataException("bridge_key_invalid");
            }
            return token;
        }

        private object Route(string path, Dictionary<string, string> query,
            out int status)
        {
            status = 200;
            if (path == "/health")
            {
                return new Dictionary<string, object>
                {
                    { "ok", true },
                    { "runtime_ready", true },
                    { "provider", "NinjaTrader" },
                    { "bridge_version", BridgeVersion },
                    { "uptime_seconds", Math.Max(0,
                        (int)(DateTime.UtcNow - startedUtc).TotalSeconds) }
                };
            }
            if (path == "/diagnostics")
            {
                return new Dictionary<string, object>
                {
                    { "ok", true },
                    { "runtime_ready", true },
                    { "provider", "NinjaTrader" },
                    { "bridge_version", BridgeVersion },
                    { "port", BridgePort },
                    { "account_count", GetAccounts().Count }
                };
            }

            List<Account> accounts = SelectAccounts(query);
            if (path == "/accounts")
                return AccountSummaries(accounts);
            if (path == "/snapshot")
                return Snapshot(accounts);
            if (path == "/positions")
                return FlattenCollection(accounts, "Positions");
            if (path == "/orders")
                return FlattenCollection(accounts, "Orders");
            if (path == "/executions")
                return FlattenCollection(accounts, "Executions");

            if (path == "/history")
            {
                return new Dictionary<string, object>
                {
                    { "supported", false },
                    { "records", new List<object>() },
                    { "scope", "current_session_only" },
                    { "reason", "ninjatrader_historical_history_not_implemented" }
                };
            }
            if (path == "/activity")
                return new List<object>();
            if (path == "/trade-performance")
            {
                return new Dictionary<string, object>
                {
                    { "supported", false },
                    { "records", new List<object>() },
                    { "scope", "current_session_native_data_only" },
                    { "reason", "ninjatrader_native_trade_matching_not_implemented" }
                };
            }
            if (path == "/trade-capture-status")
            {
                int executions = FlattenCollection(accounts, "Executions").Count;
                return new Dictionary<string, object>
                {
                    { "ok", true },
                    { "available", true },
                    { "capture_enabled", false },
                    { "scope", "current_session_execution_view" },
                    { "current_session_execution_count", executions },
                    { "historical_supported", false }
                };
            }
            if (path == "/performance" || path == "/analysis" || path == "/graph")
            {
                return new Dictionary<string, object>
                {
                    { "supported", false },
                    { "reason", "derived_analytics_not_provided_by_addon" }
                };
            }

            status = 404;
            return Error("endpoint_not_found");
        }

        private static List<Account> GetAccounts()
        {
            List<Account> result = new List<Account>();
            lock (Account.All)
            {
                foreach (Account account in Account.All)
                {
                    if (account != null && result.Count < MaxAccounts)
                        result.Add(account);
                }
            }
            return result;
        }

        private static List<Account> SelectAccounts(
            Dictionary<string, string> query)
        {
            List<Account> all = GetAccounts();
            string id;
            string name;
            query.TryGetValue("accountId", out id);
            query.TryGetValue("accountName", out name);
            if (String.IsNullOrWhiteSpace(id) && String.IsNullOrWhiteSpace(name))
                return all;

            List<Account> selected = new List<Account>();
            foreach (Account account in all)
            {
                string accountName = SafeString(GetProperty(account, "Name"));
                if (!String.IsNullOrEmpty(id) &&
                    !String.Equals(accountName, id, StringComparison.Ordinal))
                    continue;
                if (!String.IsNullOrEmpty(name) &&
                    !String.Equals(accountName, name,
                        StringComparison.OrdinalIgnoreCase))
                    continue;
                selected.Add(account);
            }
            return selected;
        }

        private static List<object> AccountSummaries(List<Account> accounts)
        {
            List<object> result = new List<object>();
            foreach (Account account in accounts)
                result.Add(AccountSummary(account));
            return result;
        }

        private static Dictionary<string, object> AccountSummary(Account account)
        {
            object connection = GetProperty(account, "Connection");
            object options = GetProperty(connection, "Options");
            string status = SafeString(GetProperty(connection, "Status"));
            return new Dictionary<string, object>
            {
                { "account_id", SafeString(GetProperty(account, "Name")) },
                { "account_name", SafeString(GetProperty(account, "Name")) },
                { "provider", SafeString(GetProperty(options, "Provider")) },
                { "connection_name", SafeString(GetProperty(options, "Name")) },
                { "connection_status", status },
                { "environment", EnvironmentForAccount(account) }
            };
        }

        private static string EnvironmentForAccount(Account account)
        {
            string name = SafeString(GetProperty(account, "Name"));
            if (String.IsNullOrEmpty(name))
                return "unknown";
            if (name.StartsWith("Sim", StringComparison.OrdinalIgnoreCase) ||
                name.StartsWith("Playback", StringComparison.OrdinalIgnoreCase))
                return "demo";
            return "unknown";
        }

        private static object ReadAccountItem(Account account, string itemName, Currency denomination)
        {
            try
            {
                // Resolve optional enum values by name so a vendor build that
                // omits an optional AccountItem can still compile the AddOn.
                AccountItem item = (AccountItem)Enum.Parse(
                    typeof(AccountItem), itemName, false);
                return SafeNumber(account.Get(item, denomination));
            }
            catch
            {
                // Some brokers/platform builds do not publish every AccountItem.
                return null;
            }
        }

        private static Dictionary<string, object> FinancialSummary(Account account)
        {
            Dictionary<string, object> result = new Dictionary<string, object>();
            Currency denomination;
            try
            {
                denomination = account.Denomination;
                result["currency"] = denomination.ToString();
            }
            catch
            {
                // Do not assume USD or expose amounts without a known denomination.
                result["currency"] = null;
                result["CashValue"] = null;
                result["NetLiquidation"] = null;
                result["BuyingPower"] = null;
                result["InitialMargin"] = null;
                result["IntradayMargin"] = null;
                result["MaintenanceMargin"] = null;
                result["RealizedProfitLoss"] = null;
                result["UnrealizedProfitLoss"] = null;
                result["GrossRealizedProfitLoss"] = null;
                result["TotalCashBalance"] = null;
                return result;
            }

            // Read each native value independently. One unsupported AccountItem
            // must not erase other values that this broker does publish.
            result["CashValue"] = ReadAccountItem(account, "CashValue", denomination);
            result["NetLiquidation"] = ReadAccountItem(account, "NetLiquidation", denomination);
            result["BuyingPower"] = ReadAccountItem(account, "BuyingPower", denomination);
            result["InitialMargin"] = ReadAccountItem(account, "InitialMargin", denomination);
            result["IntradayMargin"] = ReadAccountItem(account, "IntradayMargin", denomination);
            result["MaintenanceMargin"] = ReadAccountItem(account, "MaintenanceMargin", denomination);
            result["RealizedProfitLoss"] = ReadAccountItem(account, "RealizedProfitLoss", denomination);
            result["UnrealizedProfitLoss"] = ReadAccountItem(account, "UnrealizedProfitLoss", denomination);
            result["GrossRealizedProfitLoss"] = ReadAccountItem(account, "GrossRealizedProfitLoss", denomination);
            result["TotalCashBalance"] = ReadAccountItem(account, "TotalCashBalance", denomination);
            return result;
        }

        private static List<object> Snapshot(List<Account> accounts)
        {
            List<object> result = new List<object>();
            foreach (Account account in accounts)
            {
                result.Add(new Dictionary<string, object>
                {
                    { "account", AccountSummary(account) },
                    { "financial", FinancialSummary(account) },
                    { "positions", ProjectCollection(account, "Positions", "position") },
                    { "orders", ProjectCollection(account, "Orders", "order") },
                    { "executions", ProjectCollection(account, "Executions", "execution") }
                });
            }
            return result;
        }

        private static List<object> FlattenCollection(List<Account> accounts,
            string property)
        {
            List<object> result = new List<object>();
            foreach (Account account in accounts)
            {
                foreach (object item in ReadCollection(account, property))
                {
                    Dictionary<string, object> projected =
                        ProjectRecord(item, property.ToLowerInvariant());
                    projected["account_id"] = SafeString(GetProperty(account, "Name"));
                    result.Add(projected);
                    if (result.Count >= MaxRecordsPerEndpoint)
                        return result;
                }
            }
            return result;
        }

        private static List<object> ProjectCollection(Account account,
            string property, string recordType)
        {
            List<object> result = new List<object>();
            foreach (object item in ReadCollection(account, property))
            {
                result.Add(ProjectRecord(item, recordType));
                if (result.Count >= MaxRecordsPerAccount)
                    break;
            }
            return result;
        }

        private static Dictionary<string, object> ProjectRecord(
            object item, string recordType)
        {
            object instrument = GetProperty(item, "Instrument");
            object order = GetProperty(item, "Order");
            Dictionary<string, object> result =
                new Dictionary<string, object>
            {
                { "record_type", recordType },
                { "instrument", SafeString(GetProperty(instrument, "FullName")) },
                { "time", SafeString(GetProperty(item, "Time")) },
                { "state", SafeString(GetProperty(item, "OrderState")) },
                { "market_position", SafeString(GetProperty(item, "MarketPosition")) },
                { "quantity", SafeNumber(GetProperty(item, "Quantity")) },
                { "filled", SafeNumber(GetProperty(item, "Filled")) },
                { "average_price", SafeNumber(GetProperty(item, "AveragePrice")) },
                { "average_fill_price", SafeNumber(GetProperty(item, "AverageFillPrice")) },
                { "unrealized_pnl", SafeNumber(GetUnrealizedProfitLoss(item)) },
                { "price", SafeNumber(GetProperty(item, "Price")) },
                { "limit_price", SafeNumber(GetProperty(item, "LimitPrice")) },
                { "stop_price", SafeNumber(GetProperty(item, "StopPrice")) },
                { "action", SafeString(GetProperty(item, "OrderAction")) },
                { "order_type", SafeString(GetProperty(item, "OrderType")) },
                { "time_in_force", SafeString(GetProperty(item, "TimeInForce")) },
                { "order_id", SafeString(GetProperty(item, "OrderId")) },
                { "name", SafeString(GetProperty(item, "Name")) },
                { "execution_id", SafeString(GetProperty(item, "ExecutionId")) },
                { "commission", SafeNumber(GetProperty(item, "Commission")) },
                { "rate", SafeNumber(GetProperty(item, "Rate")) },
                { "slippage", SafeNumber(GetProperty(item, "Slippage")) },
                { "order_name", SafeString(GetProperty(order, "Name")) }
            };
            return result;
        }

        private static IEnumerable<object> ReadCollection(object target,
            string property)
        {
            object value = GetProperty(target, property);
            IEnumerable enumerable = value as IEnumerable;
            if (enumerable == null)
                return new object[0];
            List<object> result = new List<object>();
            try
            {
                // NinjaTrader documents locking each account collection while
                // enumerating because order/position/execution updates are concurrent.
                lock (value)
                {
                    foreach (object item in enumerable)
                    {
                        if (item != null)
                            result.Add(item);
                        if (result.Count >= MaxRecordsPerAccount)
                            break;
                    }
                }
            }
            catch
            {
                // An updating vendor collection is reported as an empty sample.
                result.Clear();
            }
            return result;
        }

        private static object GetProperty(object target, string property)
        {
            if (target == null)
                return null;
            try
            {
                PropertyInfo info = target.GetType().GetProperty(property,
                    BindingFlags.Public | BindingFlags.Instance);
                return info == null ? null : info.GetValue(target, null);
            }
            catch
            {
                return null;
            }
        }

        private static object GetUnrealizedProfitLoss(object target)
        {
            if (target == null)
                return null;
            try
            {
                // NinjaTrader's documented signature is
                // GetUnrealizedProfitLoss(PerformanceUnit unit, [double price]).
                MethodInfo[] methods = target.GetType().GetMethods(
                    BindingFlags.Public | BindingFlags.Instance);
                foreach (MethodInfo method in methods)
                {
                    if (!String.Equals(method.Name, "GetUnrealizedProfitLoss",
                        StringComparison.Ordinal))
                        continue;
                    ParameterInfo[] parameters = method.GetParameters();
                    if (parameters.Length == 1 &&
                        parameters[0].ParameterType == typeof(PerformanceUnit))
                        return method.Invoke(target,
                            new object[] { PerformanceUnit.Currency });
                    if (parameters.Length == 2 &&
                        parameters[0].ParameterType == typeof(PerformanceUnit) &&
                        parameters[1].IsOptional)
                        return method.Invoke(target,
                            new object[] { PerformanceUnit.Currency, Type.Missing });
                }
            }
            catch
            {
                return null;
            }
            return null;
        }

        private static string SafeString(object value)
        {
            if (value == null)
                return null;
            string text = Convert.ToString(value, CultureInfo.InvariantCulture);
            if (String.IsNullOrWhiteSpace(text) || text.Length > 256)
                return null;
            return text;
        }

        private static object SafeNumber(object value)
        {
            if (value == null)
                return null;
            try
            {
                decimal number = Convert.ToDecimal(value,
                    CultureInfo.InvariantCulture);
                return number;
            }
            catch
            {
                return null;
            }
        }

        private static Dictionary<string, object> Error(string code)
        {
            return new Dictionary<string, object>
            {
                { "ok", false },
                { "error", code }
            };
        }

        private static void WriteResponse(Stream stream, int status,
            object payload)
        {
            JavaScriptSerializer serializer = new JavaScriptSerializer();
            serializer.MaxJsonLength = MaxResponseBytes;
            serializer.RecursionLimit = 20;
            byte[] body;
            try
            {
                body = Encoding.UTF8.GetBytes(serializer.Serialize(payload));
                if (body.Length > MaxResponseBytes)
                {
                    status = 413;
                    body = Encoding.UTF8.GetBytes(
                        serializer.Serialize(Error("response_too_large")));
                }
            }
            catch
            {
                status = 500;
                body = Encoding.UTF8.GetBytes(
                    serializer.Serialize(Error("response_serialization_failed")));
            }

            string reason = status == 200 ? "OK" :
                status == 400 ? "Bad Request" :
                status == 401 ? "Unauthorized" :
                status == 404 ? "Not Found" :
                status == 405 ? "Method Not Allowed" :
                status == 413 ? "Payload Too Large" :
                status == 431 ? "Request Header Fields Too Large" :
                status == 501 ? "Not Implemented" : "Internal Server Error";

            string header = "HTTP/1.1 " + status.ToString(CultureInfo.InvariantCulture) +
                " " + reason + "\r\n" +
                "Content-Type: application/json; charset=utf-8\r\n" +
                "Content-Length: " + body.Length.ToString(CultureInfo.InvariantCulture) + "\r\n" +
                "Cache-Control: no-store\r\n" +
                "X-Content-Type-Options: nosniff\r\n" +
                "Connection: close\r\n\r\n";
            byte[] headerBytes = Encoding.ASCII.GetBytes(header);
            stream.Write(headerBytes, 0, headerBytes.Length);
            stream.Write(body, 0, body.Length);
            stream.Flush();
        }
    }
}
