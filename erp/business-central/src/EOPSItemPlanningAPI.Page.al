// Compiled against Business Central 29 symbols (al compile, CodeCop, PerTenantExtensionCop, UICop): no errors.
page 50100 "EOPS Item Planning API"
{
    PageType = API;
    APIPublisher = 'eops';
    APIGroup = 'planning';
    APIVersion = 'v1.0';
    EntityName = 'itemPlanning';
    EntitySetName = 'itemPlanning';
    SourceTable = Item;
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
                field(number; Rec."No.") { }
                field(displayName; Rec.Description) { }
                field(replenishmentSystem; Rec."Replenishment System") { }
                field(productionBomNumber; Rec."Production BOM No.") { }
                field(routingNumber; Rec."Routing No.") { }
                field(safetyStockQuantity; Rec."Safety Stock Quantity") { }
                field(leadTimeCalculation; Rec."Lead Time Calculation") { }
                field(minimumOrderQuantity; Rec."Minimum Order Quantity") { }
                field(vendorNumber; Rec."Vendor No.") { }
            }
        }
    }
}
