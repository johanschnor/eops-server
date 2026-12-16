// Compiled against Business Central 29 symbols (al compile, CodeCop, PerTenantExtensionCop, UICop): no errors.
page 50101 "EOPS Production BOM Lines API"
{
    PageType = API;
    APIPublisher = 'eops';
    APIGroup = 'planning';
    APIVersion = 'v1.0';
    EntityName = 'productionBomLine';
    EntitySetName = 'productionBomLines';
    SourceTable = "Production BOM Line";
    ODataKeyFields = SystemId;
    Editable = false;
    InsertAllowed = false;
    ModifyAllowed = false;
    DeleteAllowed = false;
    DataAccessIntent = ReadOnly;

    layout
    {
        area(Content)
        {
            repeater(Records)
            {
                field(id; Rec.SystemId) { }
                field(productionBomNumber; Rec."Production BOM No.") { }
                field(versionCode; Rec."Version Code") { }
                field(lineNumber; Rec."Line No.") { }
                field(type; Rec.Type) { }
                field(number; Rec."No.") { }
                field(quantityPer; Rec."Quantity per") { }
                field(unitOfMeasureCode; Rec."Unit of Measure Code") { }
                field(scrapPercent; Rec."Scrap %") { }
            }
        }
    }
}
