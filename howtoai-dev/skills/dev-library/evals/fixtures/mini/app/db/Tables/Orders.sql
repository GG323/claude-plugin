CREATE TABLE [dbo].[Orders] (
    [Id] INT NOT NULL PRIMARY KEY,
    [Title] NVARCHAR(200) NOT NULL,
    [SupplierId] INT NOT NULL,
    CONSTRAINT [FK_Orders_Suppliers] FOREIGN KEY ([SupplierId]) REFERENCES [dbo].[Suppliers] ([Id])
);
GO
CREATE PROCEDURE [dbo].[ArchiveOrders]
AS
    INSERT INTO [dbo].[OrderArchive] SELECT * FROM [dbo].[Orders];
GO
