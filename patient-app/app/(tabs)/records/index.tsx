import { View, Text, ScrollView, TouchableOpacity } from 'react-native';
import { useRouter } from 'expo-router';
import { MaterialCommunityIcons } from '@expo/vector-icons';
import { COLORS } from '../../../constants/colors';

export default function RecordsHubScreen() {
  const router = useRouter();

  const records = [
    { title: 'Lab Results', subtitle: 'Trends & reference ranges', icon: 'flask-outline', route: '/(tabs)/records/labs' },
    { title: 'Medications', subtitle: 'Active & past prescriptions', icon: 'pill', route: '/(tabs)/records/medications' },
    { title: 'Conditions & Allergies', subtitle: 'Diagnoses & sensitivities', icon: 'heart-pulse', route: '/(tabs)/records/conditions' },
    { title: 'Clinical Encounters', subtitle: 'Visit history & notes', icon: 'clipboard-text-outline', route: '/(tabs)/records/encounters' },
    { title: 'Documents', subtitle: 'Upload & download PDFs', icon: 'folder-open-outline', route: '/(tabs)/records/documents' },
  ];

  return (
    <ScrollView className="flex-1 bg-background p-4">
      <Text className="text-xl font-bold text-textPrimary mb-1" style={{ fontFamily: 'Inter_700Bold' }}>
        Medical Records
      </Text>
      <Text className="text-xs text-textSecondary mb-4" style={{ fontFamily: 'Inter_400Regular' }}>
        Live Synthea longitudinal EHR records synced from PostgreSQL
      </Text>
      <View className="flex-row flex-wrap justify-between">
        {records.map((item, index) => (
          <TouchableOpacity
            key={index}
            className="bg-card w-[48%] rounded-2xl p-4 mb-4 border border-border justify-center items-center shadow-sm min-h-[145px]"
            onPress={() => router.push(item.route as any)}
          >
            <View className="bg-primary/10 p-3.5 rounded-2xl mb-3">
              <MaterialCommunityIcons name={item.icon as any} size={30} color={COLORS.PRIMARY} />
            </View>
            <Text className="text-textPrimary font-semibold text-center text-sm" style={{ fontFamily: 'Inter_600SemiBold' }}>
              {item.title}
            </Text>
            <Text className="text-textSecondary text-[11px] text-center mt-1" style={{ fontFamily: 'Inter_400Regular' }}>
              {item.subtitle}
            </Text>
          </TouchableOpacity>
        ))}
      </View>
    </ScrollView>
  );
}
