// The electricity price area the factory is in. Denmark comes from Energinet, Central Europe from Energy-Charts and the
// other areas from ENTSO-E (the EOPS server then needs ENTSOE_API_TOKEN). Each area has its own time zone on the server. The value names are sent to the server.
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
}
