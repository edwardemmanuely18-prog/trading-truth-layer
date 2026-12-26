// Trading Truth Layer — NinjaTrader 8 read-only local bridge.
// Compile inside NinjaTrader 8 with New > NinjaScript Editor.
// This AddOn never submits, changes, or cancels orders.
#region Using declarations
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using NinjaTrader.Cbi;
using NinjaTrader.NinjaScript;
#endregion

namespace NinjaTrader.NinjaScript.AddOns
{
    public class TTLNinjaTraderReadOnlyBridge : AddOnBase
    {
        private const int BasePort = 17843;
        private const int PortSpan = 10000;
        private const string BridgeVersion = "0.1.0";
        private const string EntropyText = "TradingTruthLayer.NinjaTraderBridge.ApiKey.v1";
        private const int MaximumConcurrentRequests = 4;
        private const int MaximumRequestBytes = 16384;
        private const int MaximumRowsPerCollection = 1000;

        private TcpListener listener;
        private CancellationTokenSource cancellation;
        private Task listenerTask;
        private SemaphoreSlim requestSlots;
        private JavaScriptSerializer serializer;
        private string installationPath;
        private string bearerToken;
        private string accountEnvironmentPath;

        protected override void OnStateChange()
        {
            if (State == State.SetDefaults)
            {
                Name = "TTL NinjaTrader Read-Only Bridge";
                Description = "Authenticated loopback-only read access for Trading Truth Layer.";
            }
            else if (State == State.Active)
            {
                try { StartBridge(); }
                catch (Exception ex)
                {
                    Print("TTL NinjaTrader bridge did not start. Error type: " + ex.GetType().Name);
                    StopBridge();
                }
            }
            else if (State == State.Terminated)
            {
                StopBridge();
            }
        }

        private void StartBridge()
        {
            installationPath = NormalizeInstallPath(NinjaTrader.Core.Globals.InstallDir);
            int port = PortForInstallation(installationPath);
            bearerToken = LoadOrCreateBearerToken();
            string localRoot = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Trading Truth Layer", "NinjaTrader");
            accountEnvironmentPath = Path.Combine(localRoot, "account-environments-" + port.ToString() + ".json");

            serializer = new JavaScriptSerializer { MaxJsonLength = 256 * 1024 };
            requestSlots = new SemaphoreSlim(MaximumConcurrentRequests, MaximumConcurrentRequests);
            cancellation = new CancellationTokenSource();
            listener = new TcpListener(IPAddress.Loopback, port);
            listener.Start(MaximumConcurrentRequests);
            listenerTask = Task.Run(() => ListenLoop(cancellation.Token));

            Print("TTL NinjaTrader read-only bridge started on loopback port " + port.ToString()
                + " for this installation. Historical acquisition remains gated.");
        }

        private void StopBridge()
        {
            try { if (cancellation != null) cancellation.Cancel(); } catch { }
            try { if (listener != null) listener.Stop(); } catch { }
            try { if (listenerTask != null) listenerTask.Wait(1500); } catch { }
            try { if (cancellation != null) cancellation.Dispose(); } catch { }
            try { if (requestSlots != null) requestSlots.Dispose(); } catch { }

            listener = null;
            listenerTask = null;
            cancellation = null;
            requestSlots = null;
            bearerToken = null;
            serializer = null;
        }

        private async Task ListenLoop(CancellationToken token)
        {
            while (!token.IsCancellationRequested)
            {
                try
                {
                    if (listener == null)
                        return;

                    Task<TcpClient> pending = listener.AcceptTcpClientAsync();
                    Task completed = await Task.WhenAny(pending, Task.Delay(400, token)).ConfigureAwait(false);
                    if (completed != pending)
                        continue;

                    TcpClient accepted = await pending.ConfigureAwait(false);
                    Task.Run(() => HandleClient(accepted));
                }
                catch (ObjectDisposedException) { return; }
                catch (SocketException) { if (token.IsCancellationRequested) return; }
                catch (InvalidOperationException) { if (token.IsCancellationRequested) return; }
                catch { if (token.IsCancellationRequested) return; }
            }
        }

        private void HandleClient(TcpClient client)
        {
            bool slotTaken = false;
            NetworkStream stream = null;
            try
            {
                using (client)
                {
                    client.ReceiveTimeout = 2000;
                    client.SendTimeout = 2000;
                    IPEndPoint remote = client.Client.RemoteEndPoint as IPEndPoint;
                    if (remote == null || !IPAddress.IsLoopback(remote.Address))
                        return;

                    stream = client.GetStream();
                    if (!requestSlots.Wait(0))
                    {
                        WriteResponse(stream, 429, ErrorPayload("bridge_busy", "The local bridge is at its bounded request capacity."));
                        return;
                    }
                    slotTaken = true;

                    string[] lines = ReadHeaderBlock(stream).Split(new[] { "\r\n" }, StringSplitOptions.None);
                    if (lines.Length == 0)
                    {
                        WriteResponse(stream, 400, ErrorPayload("request_invalid", "The HTTP request is invalid."));
                        return;
                    }

                    string[] parts = lines[0].Split(' ');
                    if (parts.Length != 3 || parts[2] != "HTTP/1.1")
                    {
                        WriteResponse(stream, 400, ErrorPayload("request_invalid", "Only HTTP/1.1 GET requests are supported."));
                        return;
                    }
                    if (!string.Equals(parts[0], "GET", StringComparison.OrdinalIgnoreCase))
                    {
                        WriteResponse(stream, 405, ErrorPayload("method_not_allowed", "Only read-only GET requests are supported."));
                        return;
                    }

                    Dictionary<string, string> headers = ParseHeaders(lines);
                    string length;
                    if (headers.TryGetValue("content-length", out length) && length != "0")
                    {
                        WriteResponse(stream, 400, ErrorPayload("request_body_not_allowed", "Request bodies are not accepted."));
                        return;
                    }
                    if (headers.ContainsKey("transfer-encoding"))
                    {
                        WriteResponse(stream, 400, ErrorPayload("request_body_not_allowed", "Transfer-encoded request bodies are not accepted."));
                        return;
                    }

                    string authorization;
                    headers.TryGetValue("authorization", out authorization);
                    if (!IsAuthorized(authorization))
                    {
                        WriteResponse(stream, 401, ErrorPayload("bridge_authentication_required", "A valid local bridge credential is required."));
                        return;
                    }

                    string target = parts[1];
                    if (string.IsNullOrEmpty(target)
                        || !target.StartsWith("/", StringComparison.Ordinal)
                        || target.StartsWith("//", StringComparison.Ordinal))
                    {
                        WriteResponse(stream, 400, ErrorPayload("request_target_invalid", "Only origin-form request targets are supported."));
                        return;
                    }

                    string path = target.Split('?')[0].TrimEnd('/');
                    Dictionary<string, string> query = ParseQuery(target);
                    object payload;
                    int status = 200;
                    switch (path)
                    {
                        case "/health": payload = HealthPayload(); break;
                        case "/capabilities": payload = CapabilitiesPayload(); break;
                        case "/accounts": payload = AccountsPayload(); break;
                        case "/orders": payload = CollectionPayload("orders", query); break;
                        case "/executions": payload = CollectionPayload("executions", query); break;
                        case "/positions": payload = CollectionPayload("positions", query); break;
                        case "/history":
                            status = 409;
                            payload = ErrorPayload(
                                "historical_source_unavailable",
                                "The AddOn exposes current-session collections only. No historical checkpoint may advance.");
                            break;
                        default:
                            status = 404;
                            payload = ErrorPayload("endpoint_not_found", "The requested read-only endpoint is not available.");
                            break;
                    }
                    WriteResponse(stream, status, payload);
                }
            }
            catch (Exception ex)
            {
                try
                {
                    if (stream != null)
                    {
                        WriteResponse(stream, 500, ErrorPayload(
                            "bridge_request_failed",
                            "The local bridge request failed (" + ex.GetType().Name + ")."));
                    }
                }
                catch { }
            }
            finally
            {
                if (slotTaken)
                {
                    try { requestSlots.Release(); } catch { }
                }
            }
        }

        private static string ReadHeaderBlock(NetworkStream stream)
        {
            List<byte> bytes = new List<byte>();
            int state = 0;
            while (bytes.Count < MaximumRequestBytes)
            {
                int next = stream.ReadByte();
                if (next < 0)
                    throw new IOException("Client closed before request headers were complete.");
                bytes.Add((byte)next);
                state = state == 0 && next == 13 ? 1
                    : state == 1 && next == 10 ? 2
                    : state == 2 && next == 13 ? 3
                    : state == 3 && next == 10 ? 4
                    : next == 13 ? 1 : 0;
                if (state == 4)
                    return Encoding.ASCII.GetString(bytes.ToArray());
            }
            throw new InvalidDataException("Request headers exceeded their permitted size.");
        }

        private static Dictionary<string, string> ParseHeaders(string[] lines)
        {
            Dictionary<string, string> result = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 1; i < lines.Length; i++)
            {
                if (string.IsNullOrEmpty(lines[i]))
                    continue;
                int colon = lines[i].IndexOf(':');
                if (colon <= 0)
                    throw new InvalidDataException("Malformed HTTP header.");
                string name = lines[i].Substring(0, colon).Trim();
                string value = lines[i].Substring(colon + 1).Trim();
                if (name.Length > 64 || value.Length > 4096)
                    throw new InvalidDataException("HTTP header too large.");
                result[name] = value;
            }
            return result;
        }

        private static Dictionary<string, string> ParseQuery(string target)
        {
            Dictionary<string, string> result = new Dictionary<string, string>(StringComparer.Ordinal);
            int question = target.IndexOf('?');
            if (question < 0 || question == target.Length - 1)
                return result;

            foreach (string part in target.Substring(question + 1).Split('&'))
            {
                string[] pair = part.Split(new[] { '=' }, 2);
                string key = Uri.UnescapeDataString(pair[0].Replace("+", " "));
                string value = pair.Length > 1 ? Uri.UnescapeDataString(pair[1].Replace("+", " ")) : string.Empty;
                if (key.Length <= 64 && value.Length <= 256)
                    result[key] = value;
            }
            return result;
        }

        private bool IsAuthorized(string header)
        {
            const string prefix = "Bearer ";
            if (string.IsNullOrWhiteSpace(header)
                || bearerToken == null
                || !header.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                return false;

            return FixedTimeEquals(
                Encoding.UTF8.GetBytes(bearerToken),
                Encoding.UTF8.GetBytes(header.Substring(prefix.Length).Trim()));
        }

        private object HealthPayload()
        {
            return new Dictionary<string, object>
            {
                { "ok", true },
                { "runtime_ready", true },
                { "provider_key", "ninjatrader" },
                { "provider_version", typeof(Account).Assembly.GetName().Version.ToString() },
                { "bridge_version", BridgeVersion },
                { "installation_path", installationPath },
                { "port", PortForInstallation(installationPath) },
                { "scope", "read_only_local_current_session" },
                { "historical_complete", false },
                { "incremental_complete", false }
            };
        }

        private object CapabilitiesPayload()
        {
            return new Dictionary<string, object>
            {
                { "provider_key", "ninjatrader" },
                { "read_only", true },
                { "account_discovery", true },
                { "current_session_orders", true },
                { "current_session_executions", true },
                { "current_positions", true },
                { "history_coverage", "current_session_only" },
                { "historical_complete", false },
                { "incremental_complete", false },
                { "checkpoint_eligible", false },
                { "reason_code", "ninjatrader_historical_account_backfill_not_supported" }
            };
        }

        private object AccountsPayload()
        {
            Dictionary<string, string> environments = LoadAccountEnvironments();
            List<object> rows = new List<object>();
            Account[] accounts;
            lock (Account.All)
                accounts = Account.All.ToArray();

            foreach (Account account in accounts)
            {
                if (account == null)
                    continue;

                string environment;
                if (!environments.TryGetValue(account.Name ?? string.Empty, out environment))
                    environment = "unknown";
                string connectionName = SafeAccountConnectionName(account);

                rows.Add(new Dictionary<string, object>
                {
                    { "account_id", SafeText(account.Name, 128) },
                    { "account_name", SafeText(account.Name, 96) },
                    { "provider", connectionName },
                    { "broker", connectionName },
                    { "server_name", connectionName },
                    { "environment", environment },
                    { "connection_status", SafeConnectionState(account) },
                    { "currency", SafeText(Convert.ToString(account.Denomination), 8) },
                    { "installation_path", installationPath },
                    { "source", "NinjaTrader.AddOn.Account.All" }
                });
            }
            return rows;
        }

        private object CollectionPayload(string collection, Dictionary<string, string> query)
        {
            string accountId;
            if (!query.TryGetValue("accountId", out accountId) || string.IsNullOrWhiteSpace(accountId))
                return ErrorPayload("account_id_required", "An exact accountId query parameter is required.");

            Account[] accounts;
            lock (Account.All)
                accounts = Account.All.ToArray();

            Account selected = accounts.FirstOrDefault(a => a != null
                && string.Equals(a.Name, accountId, StringComparison.Ordinal));
            if (selected == null)
                return ErrorPayload("account_not_found", "The requested account is not present in this NinjaTrader installation.");

            if (collection == "orders") return SnapshotOrders(selected);
            if (collection == "executions") return SnapshotExecutions(selected);
            if (collection == "positions") return SnapshotPositions(selected);
            return ErrorPayload("endpoint_not_found", "The requested collection is not available.");
        }

        private object SnapshotOrders(Account account)
        {
            List<object> rows = new List<object>();
            Order[] orders;
            lock (account.Orders)
                orders = account.Orders.ToArray();

            foreach (Order order in orders)
            {
                if (order == null) continue;
                rows.Add(new Dictionary<string, object>
                {
                    { "order_id", ReadProperty(order, "OrderId") },
                    { "instrument", ReadNestedProperty(order, "Instrument", "FullName") },
                    { "name", ReadProperty(order, "Name") },
                    { "side", ReadProperty(order, "OrderAction") },
                    { "type", ReadProperty(order, "OrderType") },
                    { "state", ReadProperty(order, "OrderState") },
                    { "quantity", ReadProperty(order, "Quantity") },
                    { "filled", ReadProperty(order, "Filled") },
                    { "limit_price", ReadProperty(order, "LimitPrice") },
                    { "stop_price", ReadProperty(order, "StopPrice") },
                    { "time", ReadDateTime(order, "Time") },
                    { "time_in_force", ReadProperty(order, "TimeInForce") }
                });
                if (rows.Count >= MaximumRowsPerCollection) break;
            }
            return new Dictionary<string, object>
            {
                { "orders", rows },
                { "coverage", "current_session_only" },
                { "complete", false }
            };
        }

        private object SnapshotExecutions(Account account)
        {
            List<object> rows = new List<object>();
            Execution[] executions;
            lock (account.Executions)
                executions = account.Executions.ToArray();

            foreach (Execution execution in executions)
            {
                if (execution == null) continue;
                rows.Add(new Dictionary<string, object>
                {
                    { "execution_id", SafeText(execution.ExecutionId, 128) },
                    { "order_id", SafeText(execution.OrderId, 128) },
                    { "instrument", execution.Instrument == null ? null : SafeText(execution.Instrument.FullName, 96) },
                    { "side", Convert.ToString(execution.MarketPosition) },
                    { "quantity", execution.Quantity },
                    { "price", execution.Price },
                    { "fee", execution.Commission },
                    { "time", execution.Time.ToUniversalTime().ToString("o") }
                });
                if (rows.Count >= MaximumRowsPerCollection) break;
            }
            return new Dictionary<string, object>
            {
                { "executions", rows },
                { "coverage", "current_session_only" },
                { "complete", false }
            };
        }

        private object SnapshotPositions(Account account)
        {
            List<object> rows = new List<object>();
            Position[] positions;
            lock (account.Positions)
                positions = account.Positions.ToArray();

            foreach (Position position in positions)
            {
                if (position == null) continue;
                rows.Add(new Dictionary<string, object>
                {
                    { "instrument", position.Instrument == null ? null : SafeText(position.Instrument.FullName, 96) },
                    { "market_position", Convert.ToString(position.MarketPosition) },
                    { "quantity", position.Quantity },
                    { "average_price", position.AveragePrice }
                });
                if (rows.Count >= MaximumRowsPerCollection) break;
            }
            return new Dictionary<string, object>
            {
                { "positions", rows },
                { "coverage", "current_snapshot" },
                { "complete", false }
            };
        }

        private Dictionary<string, string> LoadAccountEnvironments()
        {
            try
            {
                if (!File.Exists(accountEnvironmentPath))
                    return new Dictionary<string, string>(StringComparer.Ordinal);

                Dictionary<string, object> raw = serializer.Deserialize<Dictionary<string, object>>(
                    File.ReadAllText(accountEnvironmentPath, Encoding.UTF8));
                Dictionary<string, string> result = new Dictionary<string, string>(StringComparer.Ordinal);
                if (raw == null) return result;
                foreach (KeyValuePair<string, object> item in raw)
                {
                    string value = Convert.ToString(item.Value);
                    if (value == "demo" || value == "live")
                        result[item.Key] = value;
                }
                return result;
            }
            catch
            {
                return new Dictionary<string, string>(StringComparer.Ordinal);
            }
        }

        private static string SafeAccountConnectionName(Account account)
        {
            try
            {
                object options = ReadObjectProperty(account.Connection, "Options");
                return SafeText(Convert.ToString(ReadObjectProperty(options, "Name")), 64) ?? "Unknown connection";
            }
            catch { return "Unknown connection"; }
        }

        private static string SafeConnectionState(Account account)
        {
            try
            {
                string state = Convert.ToString(ReadObjectProperty(account.Connection, "Status"));
                return state.IndexOf("Connected", StringComparison.OrdinalIgnoreCase) >= 0
                    ? "connected"
                    : "disconnected";
            }
            catch { return "unknown"; }
        }

        private static object ReadObjectProperty(object target, string name)
        {
            if (target == null) return null;
            PropertyInfo property = target.GetType().GetProperty(name, BindingFlags.Instance | BindingFlags.Public);
            return property == null ? null : property.GetValue(target, null);
        }

        private static object ReadProperty(object target, string name)
        {
            object value = ReadObjectProperty(target, name);
            if (value == null) return null;
            if (value is DateTime) return ((DateTime)value).ToUniversalTime().ToString("o");
            if (value is Enum || value is string || value is bool || value is int || value is long
                || value is double || value is decimal)
                return value;
            return SafeText(Convert.ToString(value), 128);
        }

        private static object ReadNestedProperty(object target, string outerName, string innerName)
        {
            return ReadProperty(ReadObjectProperty(target, outerName), innerName);
        }

        private static string ReadDateTime(object target, string name)
        {
            object value = ReadObjectProperty(target, name);
            return value is DateTime ? ((DateTime)value).ToUniversalTime().ToString("o") : null;
        }

        private static string SafeText(string value, int maximumLength)
        {
            if (string.IsNullOrWhiteSpace(value) || value.Length > maximumLength || value.Any(char.IsControl))
                return null;
            return value.Trim();
        }

        private static object ErrorPayload(string code, string message)
        {
            return new Dictionary<string, object>
            {
                { "success", false },
                { "code", code },
                { "message", message }
            };
        }

        private static void WriteResponse(NetworkStream stream, int status, object payload)
        {
            byte[] body = Encoding.UTF8.GetBytes(
                new JavaScriptSerializer { MaxJsonLength = 256 * 1024 }.Serialize(payload));
            string reason = status == 200 ? "OK"
                : status == 400 ? "Bad Request"
                : status == 401 ? "Unauthorized"
                : status == 403 ? "Forbidden"
                : status == 404 ? "Not Found"
                : status == 405 ? "Method Not Allowed"
                : status == 409 ? "Conflict"
                : status == 429 ? "Too Many Requests"
                : "Internal Server Error";
            string headers = "HTTP/1.1 " + status.ToString() + " " + reason + "\r\n"
                + "Content-Type: application/json; charset=utf-8\r\n"
                + "Content-Length: " + body.Length.ToString() + "\r\n"
                + "Cache-Control: no-store\r\n"
                + "X-Content-Type-Options: nosniff\r\n"
                + "Connection: close\r\n\r\n";
            byte[] header = Encoding.ASCII.GetBytes(headers);
            stream.Write(header, 0, header.Length);
            stream.Write(body, 0, body.Length);
            stream.Flush();
        }

        private string LoadOrCreateBearerToken()
        {
            string root = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Trading Truth Layer", "NinjaTrader");
            Directory.CreateDirectory(root);
            string path = Path.Combine(root, "bridge-token.dpapi.json");
            byte[] entropy = Encoding.UTF8.GetBytes(EntropyText);

            if (File.Exists(path))
            {
                Dictionary<string, object> envelope = serializer.Deserialize<Dictionary<string, object>>(
                    File.ReadAllText(path, Encoding.UTF8));
                if (envelope == null || Convert.ToInt32(envelope["schema_version"]) != 1
                    || Convert.ToString(envelope["protection"]) != "windows-dpapi-current-user")
                    throw new InvalidDataException("Invalid bridge identity envelope.");

                byte[] ciphertext = Convert.FromBase64String(Convert.ToString(envelope["ciphertext"]));
                string existing = Encoding.ASCII.GetString(
                    ProtectedData.Unprotect(ciphertext, entropy, DataProtectionScope.CurrentUser));
                if (existing.Length != 43 || existing.Any(c => !(char.IsLetterOrDigit(c) || c == '_' || c == '-')))
                    throw new InvalidDataException("Invalid bridge identity token.");
                return existing;
            }

            byte[] tokenBytes = new byte[32];
            using (RandomNumberGenerator generator = RandomNumberGenerator.Create()) generator.GetBytes(tokenBytes);
            string token = Convert.ToBase64String(tokenBytes).TrimEnd('=').Replace('+', '-').Replace('/', '_');
            byte[] ciphertextNew = ProtectedData.Protect(
                Encoding.ASCII.GetBytes(token), entropy, DataProtectionScope.CurrentUser);
            Dictionary<string, object> envelopeNew = new Dictionary<string, object>
            {
                { "schema_version", 1 },
                { "protection", "windows-dpapi-current-user" },
                { "ciphertext", Convert.ToBase64String(ciphertextNew) }
            };

            string temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            File.WriteAllText(temporary, new JavaScriptSerializer().Serialize(envelopeNew), Encoding.UTF8);
            if (File.Exists(path)) File.Delete(path);
            File.Move(temporary, path);
            return token;
        }

        private static bool FixedTimeEquals(byte[] left, byte[] right)
        {
            int difference = left.Length ^ right.Length;
            int maximum = Math.Max(left.Length, right.Length);
            for (int index = 0; index < maximum; index++)
            {
                byte a = index < left.Length ? left[index] : (byte)0;
                byte b = index < right.Length ? right[index] : (byte)0;
                difference |= a ^ b;
            }
            return difference == 0;
        }

        private static string NormalizeInstallPath(string value)
        {
            string normalized = Path.GetFullPath(value ?? string.Empty)
                .Replace('/', '\\')
                .TrimEnd('\\')
                .ToLowerInvariant();
            if (string.IsNullOrWhiteSpace(normalized) || normalized.Length > 1024)
                throw new InvalidOperationException("NinjaTrader installation path is invalid.");
            return normalized;
        }

        private static int PortForInstallation(string path)
        {
            byte[] input = Encoding.UTF8.GetBytes(NormalizeInstallPath(path));
            byte[] hash;
            using (SHA256 sha = SHA256.Create()) hash = sha.ComputeHash(input);
            int slot = (((int)hash[0] << 8) | hash[1]) % PortSpan;
            return BasePort + slot;
        }
    }
}
