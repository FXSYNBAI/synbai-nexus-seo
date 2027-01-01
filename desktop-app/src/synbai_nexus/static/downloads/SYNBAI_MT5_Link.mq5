#property strict
#property version   "1.0"
#property description "SYNBAI Nexus read-only account pairing and heartbeat. Contains no trading functions."

input string InpBaseUrl = "https://api.fxsynbai.eu";
input string InpOneTimePairCode = "";
input string InpImportTicket = "";
input bool   InpUserConsent = false;
input int    InpHeartbeatMinutes = 5;

string g_link_token = "";
string g_token_file = "SYNBAI_MT5_Link.token";

string JsonEscape(const string value)
  {
   string out=value;
   StringReplace(out,"\\","\\\\");
   StringReplace(out,"\"","\\\"");
   StringReplace(out,"\r","\\r");
   StringReplace(out,"\n","\\n");
   return out;
  }

string ExtractJsonString(const string body,const string key)
  {
   string needle="\""+key+"\":\"";
   int start=StringFind(body,needle);
   if(start<0) return "";
   start+=StringLen(needle);
   int end=StringFind(body,"\"",start);
   if(end<0) return "";
   return StringSubstr(body,start,end-start);
  }

bool HttpPost(const string endpoint,const string json,const string bearer,string &response)
  {
   string headers="Content-Type: application/json\r\n";
   if(bearer!="") headers+="Authorization: Bearer "+bearer+"\r\n";
   char data[];
   int count=StringToCharArray(json,data,0,WHOLE_ARRAY,CP_UTF8);
   if(count>0) ArrayResize(data,count-1);
   char result[];
   string response_headers;
   int code=WebRequest("POST",InpBaseUrl+endpoint,headers,12000,data,result,response_headers);
   if(code<200 || code>=300)
     {
      Print("SYNBAI MT5 Link request failed. HTTP ",code,". Check the URL and MT5 WebRequest allow-list.");
      response=CharArrayToString(result,0,-1,CP_UTF8);
      return false;
     }
   response=CharArrayToString(result,0,-1,CP_UTF8);
   return true;
  }

bool HttpGet(const string endpoint,const string bearer,string &response)
  {
   string headers="Authorization: Bearer "+bearer+"\r\n";
   char data[];
   char result[];
   string response_headers;
   int code=WebRequest("GET",InpBaseUrl+endpoint,headers,12000,data,result,response_headers);
   if(code<200 || code>=300)
     {
      Print("SYNBAI import config request failed. HTTP ",code);
      response=CharArrayToString(result,0,-1,CP_UTF8);
      return false;
     }
   response=CharArrayToString(result,0,-1,CP_UTF8);
   return true;
  }

bool SaveLinkToken(const string token)
  {
   int handle=FileOpen(g_token_file,FILE_WRITE|FILE_TXT|FILE_ANSI);
   if(handle==INVALID_HANDLE) return false;
   FileWriteString(handle,token);
   FileClose(handle);
   return true;
  }

string LoadLinkToken()
  {
   int handle=FileOpen(g_token_file,FILE_READ|FILE_TXT|FILE_ANSI);
   if(handle==INVALID_HANDLE) return "";
   string token=FileReadString(handle);
   FileClose(handle);
   return token;
  }

string AccountMetadataJson()
  {
   string login=LongToString(AccountInfoInteger(ACCOUNT_LOGIN));
   string broker=AccountInfoString(ACCOUNT_COMPANY);
   string server=AccountInfoString(ACCOUNT_SERVER);
   bool demo=(AccountInfoInteger(ACCOUNT_TRADE_MODE)==ACCOUNT_TRADE_MODE_DEMO);
   int build=(int)TerminalInfoInteger(TERMINAL_BUILD);
   return "{\"account_login\":\""+JsonEscape(login)+"\",\"broker\":\""+JsonEscape(broker)+
          "\",\"server_name\":\""+JsonEscape(server)+"\",\"is_demo\":"+(demo?"true":"false")+
          ",\"terminal_version\":\""+IntegerToString(build)+"\"}";
  }

bool PairTerminal()
  {
   string response;
   string metadata=AccountMetadataJson();
   string json="{\"pair_code\":\""+JsonEscape(InpOneTimePairCode)+"\","+StringSubstr(metadata,1);
   if(!HttpPost("/api/mt5/pair",json,"",response)) return false;
   string token=ExtractJsonString(response,"link_token");
   if(token=="")
     {
      Print("SYNBAI pairing response did not include a link token.");
      return false;
     }
   if(!SaveLinkToken(token))
     {
      Print("Pairing succeeded, but the local token file could not be saved. Keep this terminal folder private.");
      return false;
     }
   g_link_token=token;
   return true;
  }

bool SendHeartbeat()
  {
   string response;
   return HttpPost("/api/mt5/heartbeat",AccountMetadataJson(),g_link_token,response);
  }

ENUM_TIMEFRAMES ParseTimeframe(const string value)
  {
   if(value=="M1") return PERIOD_M1;
   if(value=="M5") return PERIOD_M5;
   if(value=="M15") return PERIOD_M15;
   if(value=="M30") return PERIOD_M30;
   if(value=="H1") return PERIOD_H1;
   return PERIOD_CURRENT;
  }

datetime ParseIsoTime(string value)
  {
   StringReplace(value,"-",".");
   StringReplace(value,"T"," ");
   StringReplace(value,"Z","");
   int plus=StringFind(value,"+");
   if(plus>0) value=StringSubstr(value,0,plus);
   return StringToTime(value);
  }

bool ImportSelectedRates()
  {
   string config;
   string path="/api/mt5/import/config?ticket="+InpImportTicket;
   if(!HttpGet(path,g_link_token,config)) return false;
   string symbol=ExtractJsonString(config,"symbol");
   string timeframe=ExtractJsonString(config,"timeframe");
   datetime from=ParseIsoTime(ExtractJsonString(config,"start_time"));
   datetime to=ParseIsoTime(ExtractJsonString(config,"end_time"));
   ENUM_TIMEFRAMES tf=ParseTimeframe(timeframe);
   if(symbol=="" || tf==PERIOD_CURRENT || from<=0 || to<=from)
     {
      Print("MT5 import request configuration is invalid.");
      return false;
     }
   SymbolSelect(symbol,true);
   int digits=(int)SymbolInfoInteger(symbol,SYMBOL_DIGITS);
   MqlRates rates[];
   ArraySetAsSeries(rates,false);
   int total=CopyRates(symbol,tf,from,to,rates);
   if(total<=0 || total>200000)
     {
      Print("No rates returned or selected range exceeds 200000 bars. Error ",GetLastError());
      return false;
     }
   const int batch=500;
   int chunk=0;
   for(int offset=0;offset<total;offset+=batch)
     {
      int count=MathMin(batch,total-offset);
      bool final=(offset+count>=total);
      string json="{\"ticket\":\""+JsonEscape(InpImportTicket)+"\",\"chunk_index\":"+IntegerToString(chunk)+
                  ",\"complete\":"+(final?"true":"false")+",\"bars\":[";
      for(int i=0;i<count;i++)
        {
         if(i>0) json+=",";
         MqlRates r=rates[offset+i];
         string stamp=TimeToString(r.time,TIME_DATE|TIME_SECONDS);
         json+="{\"datetime\":\""+JsonEscape(stamp)+"\",\"open\":"+DoubleToString(r.open,digits)+
               ",\"high\":"+DoubleToString(r.high,digits)+",\"low\":"+DoubleToString(r.low,digits)+
               ",\"close\":"+DoubleToString(r.close,digits)+",\"tick_volume\":"+LongToString(r.tick_volume)+
               ",\"real_volume\":"+LongToString(r.real_volume)+",\"spread\":"+IntegerToString(r.spread)+"}";
        }
      json+="]}";
      string response;
      if(!HttpPost("/api/mt5/import/chunk",json,g_link_token,response)) return false;
      chunk++;
     }
   Print("Imported ",total," user-selected OHLC bars from ",symbol," ",timeframe,". Server time preserved without timezone conversion.");
   return true;
  }

int OnInit()
  {
   if(!InpUserConsent)
     {
      Print("Pairing is disabled until you set InpUserConsent=true after reviewing the read-only data policy.");
      return INIT_PARAMETERS_INCORRECT;
     }
   if(StringFind(InpBaseUrl,"https://")!=0)
     {
      Print("SYNBAI MT5 Link requires HTTPS.");
      return INIT_PARAMETERS_INCORRECT;
     }
   if(InpOneTimePairCode!="")
     {
      if(!PairTerminal()) return INIT_FAILED;
     }
   else
      g_link_token=LoadLinkToken();
   if(g_link_token=="")
     {
      Print("No link token found. Generate a fresh one-time pairing code in the SYNBAI console.");
      return INIT_FAILED;
     }
   if(!SendHeartbeat()) return INIT_FAILED;
   if(InpImportTicket!="" && !ImportSelectedRates())
      Print("Selected history import did not complete. The ticket can be retried while it remains valid.");
   EventSetTimer(MathMax(1,InpHeartbeatMinutes)*60);
   Print("SYNBAI MT5 Link connected in read-only mode. No trading APIs are included.");
   return INIT_SUCCEEDED;
  }

void OnTimer()
  {
   if(g_link_token!="") SendHeartbeat();
  }

void OnTick()
  {
   // Deliberately empty. This connector never places, modifies or closes an order.
  }

void OnDeinit(const int reason)
  {
   EventKillTimer();
  }
