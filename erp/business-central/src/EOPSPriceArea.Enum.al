// The electricity price area the factory is in: Denmark, every EU price zone, Norway and Switzerland. Denmark comes from
// Energinet, Ireland from ENTSO-E (the EOPS server then needs ENTSOE_API_TOKEN), all others from Energy-Charts. Each area
// has its own time zone on the server. The value names are sent to the server (IT_CNOR is read as IT-CNOR).
enum 50103 "EOPS Price Area"
{
    Extensible = false;
    Caption = 'Price Area';

    value(0; DK1) { Caption = 'DK1 (Denmark West)'; }
    value(1; DK2) { Caption = 'DK2 (Denmark East)'; }
    value(10; DE) { Caption = 'DE (Germany and Luxembourg)'; }
    value(11; NL) { Caption = 'NL (Netherlands)'; }
    value(12; BE) { Caption = 'BE (Belgium)'; }
    value(13; FR) { Caption = 'FR (France)'; }
    value(14; AT) { Caption = 'AT (Austria)'; }
    value(15; CH) { Caption = 'CH (Switzerland)'; }
    value(16; PL) { Caption = 'PL (Poland)'; }
    value(17; IT) { Caption = 'IT (Northern Italy)'; }
    value(20; SE1) { Caption = 'SE1 (Sweden: Luleå)'; }
    value(21; SE2) { Caption = 'SE2 (Sweden: Sundsvall)'; }
    value(22; SE3) { Caption = 'SE3 (Sweden: Stockholm)'; }
    value(23; SE4) { Caption = 'SE4 (Sweden: Malmö)'; }
    value(30; NO1) { Caption = 'NO1 (Norway: Oslo)'; }
    value(31; NO2) { Caption = 'NO2 (Norway: Kristiansand)'; }
    value(32; NO3) { Caption = 'NO3 (Norway: Trondheim)'; }
    value(33; NO4) { Caption = 'NO4 (Norway: Tromsø)'; }
    value(34; NO5) { Caption = 'NO5 (Norway: Bergen)'; }
    value(40; FI) { Caption = 'FI (Finland)'; }
    value(41; EE) { Caption = 'EE (Estonia)'; }
    value(42; LV) { Caption = 'LV (Latvia)'; }
    value(43; LT) { Caption = 'LT (Lithuania)'; }
    value(50; ES) { Caption = 'ES (Spain)'; }
    value(51; PT) { Caption = 'PT (Portugal)'; }
    value(52; GR) { Caption = 'GR (Greece)'; }
    value(60; CZ) { Caption = 'CZ (Czechia)'; }
    value(61; SK) { Caption = 'SK (Slovakia)'; }
    value(62; HU) { Caption = 'HU (Hungary)'; }
    value(63; SI) { Caption = 'SI (Slovenia)'; }
    value(64; HR) { Caption = 'HR (Croatia)'; }
    value(65; RO) { Caption = 'RO (Romania)'; }
    value(66; BG) { Caption = 'BG (Bulgaria)'; }
    value(70; IT_CNOR) { Caption = 'IT-CNOR (Italy: Centre-North)'; }
    value(71; IT_CSUD) { Caption = 'IT-CSUD (Italy: Centre-South)'; }
    value(72; IT_SUD) { Caption = 'IT-SUD (Italy: South)'; }
    value(73; IT_CALA) { Caption = 'IT-CALA (Italy: Calabria)'; }
    value(74; IT_SICI) { Caption = 'IT-SICI (Italy: Sicily)'; }
    value(75; IT_SARD) { Caption = 'IT-SARD (Italy: Sardinia)'; }
    value(80; IE) { Caption = 'IE (Ireland and Northern Ireland)'; }
}
