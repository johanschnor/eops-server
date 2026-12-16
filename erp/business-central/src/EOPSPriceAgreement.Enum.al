// The company's electricity contract: spot price per hour, or a fixed price per kWh (the grid tariff comes on top of both).
enum 50100 "EOPS Price Agreement"
{
    Extensible = false;
    Caption = 'Price Agreement';

    value(0; Spot) { Caption = 'Spot Price'; }
    value(1; Fixed) { Caption = 'Fixed Price'; }
}
