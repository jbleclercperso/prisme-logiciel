# Fausse fenetre de logiciel pour les essais : un nom, un type, un moteur, un bouton.
# Ecrit "nom|type|moteur" dans le fichier donne quand on clique sur Lancer.
param([string]$Sortie = "$env:TEMP\atelier_essai.txt")
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$f = New-Object System.Windows.Forms.Form
$f.Text = "Atelier essai"; $f.Width = 420; $f.Height = 300; $f.StartPosition = "Manual"; $f.Left = 60; $f.Top = 60
$l1 = New-Object System.Windows.Forms.Label; $l1.Text = "Nom du projet"; $l1.Left = 20; $l1.Top = 20; $l1.Width = 110
$nom = New-Object System.Windows.Forms.TextBox; $nom.Left = 140; $nom.Top = 18; $nom.Width = 230; $nom.AccessibleName = "Nom du projet"
$l2 = New-Object System.Windows.Forms.Label; $l2.Text = "Type de projet"; $l2.Left = 20; $l2.Top = 60; $l2.Width = 110
$type = New-Object System.Windows.Forms.ComboBox; $type.Left = 140; $type.Top = 58; $type.Width = 230
$type.DropDownStyle = "DropDownList"; $type.AccessibleName = "Type de projet"
[void]$type.Items.AddRange(@("Application", "Logiciel", "Site")); $type.SelectedIndex = 2
$g = New-Object System.Windows.Forms.GroupBox; $g.Text = "Moteur"; $g.Left = 20; $g.Top = 100; $g.Width = 350; $g.Height = 70
$r1 = New-Object System.Windows.Forms.RadioButton; $r1.Text = "Essentiel"; $r1.Left = 20; $r1.Top = 28; $r1.Width = 120
$r2 = New-Object System.Windows.Forms.RadioButton; $r2.Text = "Ambitieux"; $r2.Left = 170; $r2.Top = 28; $r2.Width = 120
$g.Controls.AddRange(@($r1, $r2))
$b = New-Object System.Windows.Forms.Button; $b.Text = "Lancer"; $b.Left = 270; $b.Top = 190; $b.Width = 100
$b.Add_Click({
    $moteur = if ($r1.Checked) { "Essentiel" } elseif ($r2.Checked) { "Ambitieux" } else { "aucun" }
    [System.IO.File]::WriteAllText($Sortie, ($nom.Text + "|" + $type.SelectedItem + "|" + $moteur))
})
$f.Controls.AddRange(@($l1, $nom, $l2, $type, $g, $b))
[void]$f.ShowDialog()
